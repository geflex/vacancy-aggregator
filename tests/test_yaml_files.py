"""Config files besides settings.yaml as text in the settings' YAML tab (spec 001 §8.5)."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.chat.store import ChatConfigStore, get_chat_store
from vacancy_aggregator.llm.config import LlmConfigError
from vacancy_aggregator.llm.store import LlmStore, get_llm_store
from vacancy_aggregator.places.store import PlaceStore, get_place_store
from vacancy_aggregator.skills import RegistryError, SkillStore
from vacancy_aggregator.skills.store import get_skill_store
from vacancy_aggregator.specializations import SpecializationStore
from vacancy_aggregator.specializations.store import get_specialization_store

SKILLS = "# head\nskills:\n  - name: Python  # mine\n    synonyms: [питон]\n"
LLM = (
    "# head\nproviders:\n  - id: anthropic\n    protocol: anthropic\n"
    "presets:\n  - id: a\n    provider: anthropic\n    model: m1\n"
)


def test_registry_save_raw_checks_and_keeps_the_text(tmp_path: Path) -> None:
    path = tmp_path / "skills.yaml"
    path.write_text(SKILLS, encoding="utf-8")
    store = SkillStore(path)
    assert store.raw() == SKILLS
    text = SKILLS + "  - name: Go  # added by hand\n"
    assert [e.name for e in store.save_raw(text).entries] == ["Python", "Go"]
    assert path.read_text(encoding="utf-8") == text and store.errors == []
    with pytest.raises(RegistryError):
        store.save_raw(text + "  - name: go\n")  # a duplicate: the file stays
    assert path.read_text(encoding="utf-8") == text
    with pytest.raises(RegistryError):
        store.save_raw("skills: [\n")
    assert [e.name for e in store.registry.entries] == ["Python", "Go"]


def test_llm_save_raw(tmp_path: Path) -> None:
    path = tmp_path / "llm.yaml"
    path.write_text(LLM, encoding="utf-8")
    store = LlmStore(path)
    assert store.save_raw(LLM.replace("m1", "m2")).preset("a").model == "m2"
    with pytest.raises(LlmConfigError):
        store.save_raw(LLM.replace("provider: anthropic", "provider: nope"))
    assert "m2" in path.read_text(encoding="utf-8")


CHAT = """
prompts:
  - id: p1
    text: "Оцени."
commands:
  - id: c1
    kind: prompt
    prompt: p1
"""


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    (tmp_path / "skills.yaml").write_text(SKILLS, encoding="utf-8")
    (tmp_path / "llm.yaml").write_text(LLM, encoding="utf-8")
    (tmp_path / "chat.yaml").write_text(CHAT, encoding="utf-8")
    (tmp_path / "specializations.yaml").write_text("specializations: []\n", encoding="utf-8")
    (tmp_path / "places.yaml").write_text("countries: []\n", encoding="utf-8")
    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_skill_store] = lambda: SkillStore(tmp_path / "skills.yaml")
    app.dependency_overrides[get_llm_store] = lambda: LlmStore(tmp_path / "llm.yaml")
    app.dependency_overrides[get_chat_store] = lambda: ChatConfigStore(tmp_path / "chat.yaml")
    app.dependency_overrides[get_specialization_store] = lambda: SpecializationStore(
        tmp_path / "specializations.yaml"
    )
    app.dependency_overrides[get_place_store] = lambda: PlaceStore(tmp_path / "places.yaml")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def test_yaml_files_api(client: httpx.AsyncClient, tmp_path: Path) -> None:
    files = (await client.get("/api/settings/yaml")).json()
    assert [f["name"] for f in files] == [
        "llm",
        "chat",
        "prompts",
        "skills",
        "specializations",
        "places",
    ]
    skills = next(f for f in files if f["name"] == "skills")
    assert skills["raw"] == SKILLS and skills["errors"] == []
    assert not any("secrets" in f["path"] for f in files)

    text = SKILLS + "  - name: Go\n"
    r = await client.put("/api/settings/yaml/skills", json={"text": text, "version": "stale"})
    assert r.status_code == 409 and r.json()["detail"]["stale"] is True
    r = await client.put(
        "/api/settings/yaml/skills", json={"text": text, "version": skills["version"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["raw"] == text and (tmp_path / "skills.yaml").read_text() == text

    r = await client.put("/api/settings/yaml/skills", json={"text": "skills: [\n"})
    assert r.status_code == 422 and r.json()["detail"]["message"] == "skills.yaml не сохранён"
    assert (tmp_path / "skills.yaml").read_text() == text
    assert (await client.put("/api/settings/yaml/secrets", json={"text": ""})).status_code == 404
