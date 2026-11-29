"""The hand fill on a real Postgres with a fake model: proposals, apply, reset, the `llm`
values over a new collection, and the API errors (spec 047 §3, §6, §7)."""

import shutil
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import Vacancy, VacancyGroup
from vacancy_aggregator.domain import position_sync, vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.llm.store import LlmStore
from vacancy_aggregator.metadata import service
from vacancy_aggregator.metadata.schema import MetadataFillReply, RawSkill
from vacancy_aggregator.places import PlaceStore
from vacancy_aggregator.skills import SkillStore
from vacancy_aggregator.specializations import SpecializationStore

pytestmark = pytest.mark.db

PLACES_SEED = Path(__file__).parents[1] / "config" / "places.yaml"
SETTINGS = parse_config(
    "keywords: [python]\nsources:\n  - {id: hh, platform: hh}\n", Path("settings.yaml")
).settings
SKILLS = """
skills:
  - name: Python
    synonyms: [питон]
  - name: Kafka
  - name: Go
"""
SPECIALIZATIONS = """
specializations:
  - name: Backend
    synonyms: [бэкенд]
"""
LLM = """
providers:
  - id: anthropic
    protocol: anthropic
commands:
  - id: metadata
    name: Haiku
    kind: metadata
    provider: anthropic
    model: claude-haiku-5-5
defaults:
  metadata: metadata
"""
REPLY = MetadataFillReply(
    company="Acme Corp",
    work_format=["Remote"],
    remote_country=["Global"],
    english_level="B1+",
    experience_min="без опыта",
    skills=[RawSkill(name="питон"), RawSkill(name="Kafka")],
    reasons={
        "work_format": "в тексте удалённо",
        "remote_country": "можно из любой страны",
        "english_level": "указан B1",
        "experience_min": "без опыта",
        "skills": "требуются",
    },
)


class FakeWriter:
    def __init__(self) -> None:
        self.reply: MetadataFillReply | None = None
        self.error: Exception | None = None
        self.calls = 0
        self.messages = None

    async def ainvoke(self, messages):
        self.calls += 1
        self.messages = messages
        if self.error is not None:
            raise self.error
        if self.reply is None:
            return {
                "raw": SimpleNamespace(usage_metadata={"input_tokens": 7, "output_tokens": 0}),
                "parsed": None,
                "parsing_error": "нет вызова",
            }
        return {
            "raw": SimpleNamespace(usage_metadata={"input_tokens": 100, "output_tokens": 20}),
            "parsed": self.reply,
            "parsing_error": None,
        }


@pytest.fixture
async def client(db, tmp_path, monkeypatch):
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import (
        get_llm_store,
        get_place_store,
        get_secret_store,
        get_session,
        get_settings,
        get_skill_store,
        get_specialization_store,
    )

    (tmp_path / "skills.yaml").write_text(SKILLS, encoding="utf-8")
    (tmp_path / "specializations.yaml").write_text(SPECIALIZATIONS, encoding="utf-8")
    places_path = tmp_path / "places.yaml"
    shutil.copy(PLACES_SEED, places_path)
    skills = SkillStore(tmp_path / "skills.yaml")
    specializations = SpecializationStore(tmp_path / "specializations.yaml")
    places = PlaceStore(places_path)
    monkeypatch.setattr(vacancies, "current_registry", skills.load)
    monkeypatch.setattr(vacancies, "current_places", places.load)
    monkeypatch.setattr(vacancies, "current_specializations", specializations.load)
    for module in ("vacancy_aggregator.domain.merge", "vacancy_aggregator.domain.facets"):
        monkeypatch.setattr(f"{module}.current_places", places.load)
    (tmp_path / "llm.yaml").write_text(LLM, encoding="utf-8")
    llm = LlmStore(tmp_path / "llm.yaml")
    secrets = SecretStore(tmp_path / "data" / "secrets.yaml")
    secrets.set("anthropic", "sk-test-123456")
    writer = FakeWriter()
    monkeypatch.setattr(service, "writer_for", lambda prepared: writer)

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_skill_store] = lambda: skills
    app.dependency_overrides[get_specialization_store] = lambda: specializations
    app.dependency_overrides[get_place_store] = lambda: places
    app.dependency_overrides[get_llm_store] = lambda: llm
    app.dependency_overrides[get_secret_store] = lambda: secrets
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        await vacancies.upsert_vacancy(
            s,
            "hh",
            NormalizedVacancy(
                external_id="1",
                title="Python developer",
                description_text="Удалённо из любой страны. Английский B1. Python и Kafka.",
                metadata={"company": "Acme", "work_format": ["office"], "skills": [{"name": "Go"}]},
            ),
            {},
        )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        c.writer = writer  # type: ignore[attr-defined]
        c.db = db  # type: ignore[attr-defined]
        c.secrets = secrets  # type: ignore[attr-defined]
        c.skills = skills  # type: ignore[attr-defined]
        c.specializations = specializations  # type: ignore[attr-defined]
        c.places = places  # type: ignore[attr-defined]
        yield c


async def _fill(client) -> dict:
    client.writer.reply = REPLY
    client.writer.calls = 0
    r = await client.post("/api/vacancies/1/metadata/fill", json={})
    assert r.status_code == 200, r.text
    return r.json()


async def _vacancy(db) -> Vacancy:
    async with db.begin() as s:
        return (await s.scalars(select(Vacancy))).one()


# --- proposals -----------------------------------------------------------------------------------


async def test_fill_proposes_only_different_fields(client) -> None:
    body = await _fill(client)
    fields = {f["field"]: f for f in body["fields"]}
    assert set(fields) == {
        "company",
        "work_format",
        "remote_country",
        "english_level",
        "experience_min",
        "skills",
    }
    assert fields["work_format"]["before"] == ["office"]
    assert fields["work_format"]["before_origin"] == "platform"
    assert fields["work_format"]["after"] == ["remote"]
    assert fields["remote_country"]["after"] == ["Весь мир"]
    assert fields["english_level"]["after"] == "B1"
    assert fields["experience_min"]["after"] == 0
    assert [s["name"] for s in fields["skills"]["after"]] == ["Go", "Python", "Kafka"]
    assert fields["work_format"]["reason"] == "в тексте удалённо"
    assert body["command_id"] == "metadata" and body["model"] == "claude-haiku-5-5"
    assert (body["input_tokens"], body["output_tokens"]) == (100, 20)
    assert body["duration_ms"] >= 0 and body["warnings"] == []
    assert client.writer.calls == 1
    # The description is data; the key never reaches the prompt.
    system, human = client.writer.messages
    assert "данные" in system.content and "sk-test" not in human.content
    assert "Python developer" in human.content


async def test_fill_skips_manual_fields(client, db) -> None:
    async with db.begin() as s:
        v = (await s.scalars(select(Vacancy))).one()
        v.manual_metadata = {"company": "Своя компания"}
        position_sync.touch(s, v)
        await position_sync.apply(s)
    body = await _fill(client)
    assert "company" not in {f["field"] for f in body["fields"]}


async def test_fill_retries_and_fails_after_three_attempts(client) -> None:
    client.writer.error = RuntimeError("boom")
    r = await client.post("/api/vacancies/1/metadata/fill", json={})
    assert r.status_code == 502 and "boom" in r.json()["detail"]
    assert client.writer.calls == 3
    client.writer.error = None
    client.writer.reply = None
    r = await client.post("/api/vacancies/1/metadata/fill", json={})
    assert r.status_code == 502 and "схем" in r.json()["detail"]


async def test_fill_unavailable_and_unknown_command(client) -> None:
    client.secrets.delete("anthropic")
    r = await client.post("/api/vacancies/1/metadata/fill", json={})
    assert r.status_code == 409 and "ключ" in r.json()["detail"]
    client.secrets.set("anthropic", "sk-test-123456")
    r = await client.post("/api/vacancies/1/metadata/fill", json={"command_id": "nope"})
    assert r.status_code == 422


async def test_fill_unknown_vacancy(client) -> None:
    r = await client.post("/api/vacancies/999/metadata/fill", json={})
    assert r.status_code == 404


# --- apply and reset -----------------------------------------------------------------------------


async def test_apply_writes_with_the_llm_origin(client, db) -> None:
    body = await _fill(client)
    values = {f["field"]: f["after"] for f in body["fields"]}
    r = await client.post("/api/vacancies/1/metadata/fill/apply", json={"values": values})
    assert r.status_code == 200, r.text
    applied = r.json()
    assert set(applied["applied"]) == set(values)
    assert applied["metadata_origin"]["work_format"] == "llm"
    assert applied["filled_previous"]["work_format"] == {
        "value": ["office"],
        "origin": "platform",
    }
    assert applied["metadata"]["remote_country"] == ["Весь мир"]
    assert "Python" in [s["name"] for s in applied["metadata"]["skills"]]
    v = await _vacancy(db)
    assert v.effective_metadata["work_format"] == ["remote"]
    assert v.effective_metadata["english_level"] == "B1"
    assert ("company" in v.manual_metadata) is False

    # A second fill does not replace the original value kept for «вернуть исходное».
    r = await client.post(
        "/api/vacancies/1/metadata/fill/apply", json={"values": {"work_format": ["hybrid"]}}
    )
    assert r.status_code == 200
    assert r.json()["filled_previous"]["work_format"]["value"] == ["office"]
    assert r.json()["metadata"]["work_format"] == ["hybrid"]


async def test_apply_skips_manual_fields_and_invalid_values(client) -> None:
    async with client.db.begin() as s:
        v = (await s.scalars(select(Vacancy))).one()
        v.manual_metadata = {"company": "Своя компания"}
        position_sync.touch(s, v)
        await position_sync.apply(s)
    r = await client.post(
        "/api/vacancies/1/metadata/fill/apply",
        json={"values": {"company": "Acme Corp", "english_level": "B2"}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["skipped_manual"] == ["company"]
    assert r.json()["applied"] == ["english_level"]
    # Nothing is written on an invalid value: all or nothing.
    r = await client.post(
        "/api/vacancies/1/metadata/fill/apply",
        json={"values": {"seniority": "senior", "work_format": ["nonsense"]}},
    )
    assert r.status_code == 422
    v = await _vacancy(client.db)
    assert v.source_metadata.get("seniority") is None
    r = await client.post(
        "/api/vacancies/1/metadata/fill/apply", json={"values": {"language": "en"}}
    )
    assert r.status_code == 422


async def test_apply_skips_remote_country_without_remote(client) -> None:
    r = await client.post(
        "/api/vacancies/1/metadata/fill/apply",
        json={"values": {"work_format": ["office"], "remote_country": ["Польша"]}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["applied"] == ["work_format"]
    assert any("удалённую работу" in w for w in r.json()["warnings"])
    assert r.json()["metadata"]["work_format"] == ["office"]


async def test_location_recomputes_the_place_and_reset_returns_it(client, db) -> None:
    r = await client.post(
        "/api/vacancies/1/metadata/fill/apply", json={"values": {"location": ["Москва"]}}
    )
    assert r.status_code == 200, r.text
    assert r.json()["metadata"]["place"] == ["Москва"]
    assert r.json()["metadata_origin"]["location"] == "llm"
    # The original platform location had no place either: the reset removes the field.
    r = await client.delete("/api/vacancies/1/metadata/fill/location")
    assert r.status_code == 200, r.text
    assert "location" not in r.json()["metadata"] and "place" not in r.json()["metadata"]
    assert "location" not in r.json()["metadata_origin"]
    assert r.json()["filled_previous"] == {}


async def test_reset_restores_the_previous_value(client, db) -> None:
    await client.post(
        "/api/vacancies/1/metadata/fill/apply", json={"values": {"work_format": ["remote"]}}
    )
    r = await client.delete("/api/vacancies/1/metadata/fill/work_format")
    assert r.status_code == 200, r.text
    assert r.json()["metadata"]["work_format"] == ["office"]
    assert r.json()["metadata_origin"]["work_format"] == "platform"
    assert r.json()["filled_previous"] == {}
    r = await client.delete("/api/vacancies/1/metadata/fill/work_format")
    assert r.status_code == 422


# --- collection and re-extraction ----------------------------------------------------------------


async def test_collection_keeps_the_llm_value_and_remembers_the_platforms(client, db) -> None:
    async with db.begin() as s:
        v = (await s.scalars(select(Vacancy))).one()
        v.source_metadata = {**v.source_metadata, "work_format": ["remote"]}
        v.metadata_origin = {**v.metadata_origin, "work_format": "llm"}
        v.skills_version = None
        position_sync.touch(s, v)
        await position_sync.apply(s)
    async with db.begin() as s:
        await vacancies.upsert_vacancy(
            s,
            "hh",
            NormalizedVacancy(
                external_id="1",
                title="Python developer",
                description_text="Теперь в офисе. Python.",
                metadata={"company": "Acme", "work_format": ["office"]},
            ),
            {},
        )
    v = await _vacancy(db)
    assert v.source_metadata["work_format"] == ["remote"]
    assert v.metadata_origin["work_format"] == "llm"
    assert v.filled_previous["work_format"] == {"value": ["office"], "origin": "platform"}
    # Re-extraction (`va extract`) goes through the same rule.
    async with db.begin() as s:
        await vacancies.reextract(s)
    v = await _vacancy(db)
    assert v.source_metadata["work_format"] == ["remote"]
    assert v.metadata_origin["work_format"] == "llm"


async def test_merge_takes_the_llm_value_as_a_platform_one(client, db) -> None:
    async with db.begin() as s:
        v = (await s.scalars(select(Vacancy))).one()
        v.source_metadata = {**v.source_metadata, "english_level": "B2"}
        v.metadata_origin = {**v.metadata_origin, "english_level": "llm"}
        position_sync.touch(s, v)
        await position_sync.apply(s)
    async with db.begin() as s:
        v = (await s.scalars(select(Vacancy))).one()
        group = await s.get(VacancyGroup, v.group_id)
        assert group is not None
        assert group.merged["english_level"] == "B2"
        assert group.confirmed_metadata["english_level"] == "B2"
