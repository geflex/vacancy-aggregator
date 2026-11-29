"""Spec 037 §4.4–§7: generation, history, apply and 409s on a real Postgres, fake models."""

from types import SimpleNamespace

import httpx
import pytest
from test_cv_db import PROFILE, SETTINGS, SKILLS

from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import CvAdaptation
from vacancy_aggregator.domain import vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.llm.store import LlmStore
from vacancy_aggregator.tailor import service
from vacancy_aggregator.tailor import store as tailor_store
from vacancy_aggregator.tailor.schema import RawSuggestion, TailorReply

pytestmark = pytest.mark.db

LLM = """\
providers:
  - id: anthropic
    protocol: anthropic
commands:
  - id: tailor
    name: Haiku
    kind: tailor
    provider: anthropic
    model: claude-haiku-5-5
defaults:
  tailor: tailor
"""

REPLY = TailorReply(
    suggestions=[
        RawSuggestion(kind="title", text="Senior Python-разработчик", reason="ближе к вакансии"),
        RawSuggestion(
            kind="achievement_text",
            company_id="acme",
            achievement_id="a1",
            text="Сделал платёжный сервис",
            reason="подходит под вакансию",
        ),
        RawSuggestion(kind="group_name", category_id="fw", text="Бэкенд", reason="навыки по делу"),
    ]
)


class FakeWriter:
    def __init__(self, reply=None, error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.reply is None:
            return {
                "raw": SimpleNamespace(usage_metadata={}),
                "parsed": None,
                "parsing_error": "нет",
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
        get_resumes,
        get_secret_store,
        get_session,
        get_settings,
        get_skill_store,
    )
    from vacancy_aggregator.domain.applications import ResumeStore
    from vacancy_aggregator.skills import SkillStore

    path = tmp_path / "skills.yaml"
    path.write_text(SKILLS, encoding="utf-8")
    store = SkillStore(path)
    monkeypatch.setattr(vacancies, "current_registry", store.load)
    (tmp_path / "llm.yaml").write_text(LLM, encoding="utf-8")
    llm = LlmStore(tmp_path / "llm.yaml")
    secrets = SecretStore(tmp_path / "data" / "secrets.yaml")
    secrets.set("anthropic", "sk-test-123456")
    (tmp_path / "settings.yaml").write_text("keywords: [python]\n", encoding="utf-8")
    ConfigStore(tmp_path / "settings.yaml")
    writer = FakeWriter(REPLY)
    monkeypatch.setattr(service, "writer_for", lambda prepared: writer)

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_skill_store] = lambda: store
    app.dependency_overrides[get_resumes] = lambda: ResumeStore(tmp_path)
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_llm_store] = lambda: llm
    app.dependency_overrides[get_secret_store] = lambda: secrets
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        await vacancies.upsert_vacancy(
            s,
            "hh",
            NormalizedVacancy(
                external_id="1",
                title="Python",
                description_text="Сервис на FastAPI",
                metadata={
                    "company": "Acme",
                    "skills": [{"name": "postgres"}, {"name": "Kafka"}],
                },
            ),
            {},
        )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.put("/api/cv/profile", json={"document": PROFILE, "version": 1})
        assert r.status_code == 200, r.text
        c.writer = writer  # type: ignore[attr-defined]
        c.db = db  # type: ignore[attr-defined]
        yield c


async def variant(client, **body) -> dict:
    r = await client.post(
        "/api/cv/variants", json={"name": "Под вакансию", "vacancy_id": 1, **body}
    )
    assert r.status_code == 201, r.text
    return r.json()


async def generate(client, variant_id: int) -> dict:
    r = await client.post(f"/api/cv/variants/{variant_id}/adaptations", json={})
    assert r.status_code == 200, r.text
    return r.json()


async def test_generation_and_history(client) -> None:
    v = await variant(client)
    row = await generate(client, v["id"])
    assert row["status"] == "pending"
    assert [s["kind"] for s in row["suggestions"]] == [
        "title",
        "achievement_text",
        "group_name",
    ]
    assert "value" not in row["suggestions"][0]
    assert row["input_tokens"] == 100 and row["output_tokens"] == 20
    assert row["suggestions"][0]["before"] == "Senior Python"
    assert row["suggestions"][0]["after"] == "Senior Python-разработчик"
    assert row["warnings"] == []
    assert "РЕЗЮМЕ" in row["user_prompt"] and "ВАКАНСИЯ" in row["user_prompt"]
    history = (await client.get(f"/api/cv/variants/{v['id']}/adaptations")).json()
    assert [h["id"] for h in history] == [row["id"]]
    detail = (await client.get(f"/api/cv/adaptations/{row['id']}")).json()
    assert detail["system_prompt"] == row["system_prompt"]
    # A new generation makes the waiting one outdated.
    second = await generate(client, v["id"])
    assert second["id"] != row["id"]
    old = (await client.get(f"/api/cv/adaptations/{row['id']}")).json()
    assert old["status"] == "superseded"


async def test_apply_changes_only_the_variant(client) -> None:
    v = await variant(client)
    row = await generate(client, v["id"])
    accepted = [s["id"] for s in row["suggestions"]]
    r = await client.post(
        f"/api/cv/adaptations/{row['id']}/apply",
        json={"accepted": accepted, "base_hash": row["base_hash"]},
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["adaptation"]["status"] == "applied"
    assert {s["status"] for s in result["adaptation"]["suggestions"]} == {"applied"}
    own = result["variant"]["own"]
    assert own["title"] == {"ru": "Senior Python-разработчик"}
    assert own["companies"]["acme"]["achievements"]["a1"]["text"] == {
        "ru": "Сделал платёжный сервис"
    }
    assert own["skill_categories"]["fw"]["name"] == {"ru": "Бэкенд"}
    assert result["variant"]["resolution"]["cv"]["title"] == "Senior Python-разработчик"
    profile = (await client.get("/api/cv/profile")).json()["document"]
    assert profile["title"] == PROFILE["title"]
    assert (
        profile["companies"][0]["achievements"][0]["text"]
        == PROFILE["companies"][0]["achievements"][0]["text"]
    )
    assert profile["skill_categories"][0]["name"] == PROFILE["skill_categories"][0]["name"]
    # A closed adaptation cannot be applied again.
    again = await client.post(
        f"/api/cv/adaptations/{row['id']}/apply",
        json={"accepted": accepted, "base_hash": row["base_hash"]},
    )
    assert again.status_code == 409


async def test_apply_empty_accepted_rejects(client) -> None:
    v = await variant(client)
    row = await generate(client, v["id"])
    r = await client.post(
        f"/api/cv/adaptations/{row['id']}/apply",
        json={"accepted": [], "base_hash": row["base_hash"]},
    )
    assert r.status_code == 200
    assert r.json()["adaptation"]["status"] == "rejected"
    assert r.json()["variant"]["own"] == {}
    assert {s["status"] for s in r.json()["adaptation"]["suggestions"]} == {"rejected"}


async def test_apply_refuses_a_changed_base(client) -> None:
    v = await variant(client)
    row = await generate(client, v["id"])
    r = await client.patch(f"/api/cv/variants/{v['id']}", json={"overrides": {"lang": "en"}})
    assert r.status_code == 200
    r = await client.post(
        f"/api/cv/adaptations/{row['id']}/apply",
        json={"accepted": [row["suggestions"][0]["id"]], "base_hash": row["base_hash"]},
    )
    assert r.status_code == 409
    assert "изменилось" in r.json()["detail"]


async def test_compare_and_preview_of_accepted(client, monkeypatch) -> None:
    """The accepted suggestions as an unsaved side: the compare payload and the PDF (§5.1)."""
    from vacancy_aggregator.cv import latex

    async def build(source: str, timeout_s: float = 0) -> bytes:
        return b"%PDF-1.5\n/Type /Page\n"

    monkeypatch.setattr(latex, "build", build)
    v = await variant(client)
    row = await generate(client, v["id"])
    ids = [s["id"] for s in row["suggestions"]]

    # Nothing accepted — the candidate is the variant itself, the comparison is empty.
    empty = await client.get(f"/api/cv/adaptations/{row['id']}/compare", params={"accepted": ""})
    assert empty.status_code == 200, empty.text
    data = empty.json()
    assert data["right"]["kind"] == "variant" and data["right"]["id"] is None
    assert data["right"]["name"] == "После правок"
    assert data["report"]["changes"] == []
    assert data["text_neutral"]["left"] == data["text_neutral"]["right"]

    # Everything accepted — the title and the achievement text are the differences.
    full = await client.get(
        f"/api/cv/adaptations/{row['id']}/compare", params={"accepted": ",".join(ids)}
    )
    assert full.status_code == 200, full.text
    changes = {(c["kind"], c["what"]) for c in full.json()["report"]["changes"]}
    assert ("changed", "заголовок") in changes
    assert full.json()["text_neutral"]["left"] != full.json()["text_neutral"]["right"]
    assert full.json()["left"]["own"]["count"] == 0  # the variant itself had no edits yet

    preview = await client.get(
        f"/api/cv/adaptations/{row['id']}/preview", params={"accepted": ids[0]}
    )
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"].startswith("application/pdf")
    assert preview.content.startswith(b"%PDF")

    # The base of a variant has its own PDF (spec 032 §4).
    base = await client.get(f"/api/cv/variants/{v['id']}/base/pdf", params={"download": "false"})
    assert base.status_code == 200 and base.content.startswith(b"%PDF")

    # Unknown suggestions and a closed adaptation cannot be compared.
    unknown = await client.get(
        f"/api/cv/adaptations/{row['id']}/compare", params={"accepted": "s99"}
    )
    assert unknown.status_code == 409
    applied = await client.post(
        f"/api/cv/adaptations/{row['id']}/apply",
        json={"accepted": ids, "base_hash": row["base_hash"]},
    )
    assert applied.status_code == 200
    closed = await client.get(f"/api/cv/adaptations/{row['id']}/compare", params={"accepted": ids})
    assert closed.status_code == 409


async def test_provider_and_schema_errors_are_rows(client) -> None:
    v = await variant(client)
    client.writer.error = RuntimeError("provider is down")
    row = await generate(client, v["id"])
    assert row["status"] == "error" and "provider is down" in row["error"]
    client.writer.error = None
    client.writer.reply = None
    row = await generate(client, v["id"])
    assert row["status"] == "error" and "схем" in row["error"]
    assert client.writer.calls >= 4


async def test_no_vacancy_and_variant_errors(client) -> None:
    plain = await variant(client, vacancy_id=None)
    r = await client.post(f"/api/cv/variants/{plain['id']}/adaptations", json={})
    assert r.status_code == 409
    broken = await variant(client, overrides={"companies": {"gone": {"include": False}}})
    r = await client.post(f"/api/cv/variants/{broken['id']}/adaptations", json={})
    assert r.status_code == 422


async def test_unknown_command_is_a_409(client) -> None:
    v = await variant(client)
    r = await client.post(f"/api/cv/variants/{v['id']}/adaptations", json={"command_id": "gone"})
    assert r.status_code == 409
    assert "команды" in r.json()["detail"]


async def test_stop_stale(client) -> None:
    v = await variant(client)
    async with client.db.begin() as s:
        row = await tailor_store.start(
            s,
            variant_id=v["id"],
            vacancy_id=1,
            lang="ru",
            preset_id="tailor",
            provider_id="anthropic",
            protocol="anthropic",
            model="claude-haiku-5-5",
            base_hash="x",
        )
        adaptation_id = row.id
    async with client.db.begin() as s:
        assert await tailor_store.stop_stale(s) == 1
    async with client.db.begin() as s:
        found = await s.get(CvAdaptation, adaptation_id)
        assert found is not None and found.status == "error"
        assert found.error == tailor_store.STALE_ERROR
