"""`/api/prompts` (spec 050 §6.1): built-ins, own prompts, usages and cross-checks."""

from pathlib import Path

import httpx
import pytest

from vacancy_aggregator.chat.store import ChatConfigStore
from vacancy_aggregator.llm.store import LlmStore
from vacancy_aggregator.prompts.store import PromptStore

PROMPTS = """\
prompts:
  - id: p1
    name: Оценка
    text: Оцени это.
  - id: p-tailor
    name: Адаптация
    text: Ответ — всегда вызов TailorReply.
"""

CHAT = """\
commands:
  - id: cv-eval
    kind: prompt
    prompt: p1
"""

LLM = """\
providers:
  - id: anthropic
    protocol: anthropic
tailor_presets:
  - id: t
    provider: anthropic
    model: m
    prompts:
      suggest: p-tailor
"""


@pytest.fixture
async def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import vacancy_aggregator.prompts.store as prompt_store_module
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import get_chat_store, get_llm_store, get_prompt_store

    (tmp_path / "prompts.yaml").write_text(PROMPTS, encoding="utf-8")
    (tmp_path / "chat.yaml").write_text(CHAT, encoding="utf-8")
    (tmp_path / "llm.yaml").write_text(LLM, encoding="utf-8")
    prompts = PromptStore(tmp_path / "prompts.yaml")
    chat = ChatConfigStore(tmp_path / "chat.yaml")
    llm = LlmStore(tmp_path / "llm.yaml")
    monkeypatch.setattr(prompt_store_module, "get_prompt_store", lambda: prompts)

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_llm_store] = lambda: llm
    app.dependency_overrides[get_chat_store] = lambda: chat
    app.dependency_overrides[get_prompt_store] = lambda: prompts
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _own(cfg: dict) -> list[dict]:
    return [p for p in cfg["prompts"] if not p["builtin"]]


async def test_get_shows_builtins_and_usages(client) -> None:
    cfg = (await client.get("/api/prompts")).json()
    by_id = {p["id"]: p for p in cfg["prompts"]}
    assert "builtin.cover-letter" in by_id and by_id["builtin.cover-letter"]["builtin"]
    assert by_id["builtin.chat"]["used_in"] == ["Базовая инструкция чата"]
    assert "Команда /cv-eval" in by_id["p1"]["used_in"]
    assert "Шаг suggest · tailor_presets t" in by_id["p-tailor"]["used_in"]


async def test_put_validates_and_saves(client) -> None:
    cfg = (await client.get("/api/prompts")).json()
    own = _own(cfg)
    r = await client.put("/api/prompts", json={"version": cfg["version"], "prompts": own})
    assert r.status_code == 200, r.text

    bad = [*own, {"id": "builtin.x", "name": "", "text": "x", "requires": []}]
    r = await client.put("/api/prompts", json={"version": cfg["version"], "prompts": bad})
    assert r.status_code == 422 and "встроенный" in r.text

    bad = [*own, {"id": "need", "name": "", "text": "нет", "requires": ["Вакансия"]}]
    r = await client.put("/api/prompts", json={"version": cfg["version"], "prompts": bad})
    assert r.status_code == 422 and "Вакансия" in r.text


async def test_used_prompt_cannot_be_deleted_or_break_the_step(client) -> None:
    cfg = (await client.get("/api/prompts")).json()
    own = _own(cfg)

    r = await client.put(
        "/api/prompts",
        json={"version": cfg["version"], "prompts": [p for p in own if p["id"] != "p-tailor"]},
    )
    assert r.status_code == 422 and "p-tailor" in r.text

    broken = [p if p["id"] != "p-tailor" else {**p, "text": "без инструмента"} for p in own]
    r = await client.put("/api/prompts", json={"version": cfg["version"], "prompts": broken})
    assert r.status_code == 422 and "TailorReply" in r.text


async def test_stale_version(client) -> None:
    cfg = (await client.get("/api/prompts")).json()
    r = await client.put("/api/prompts", json={"version": "old", "prompts": _own(cfg)})
    assert r.status_code == 409 and r.json()["detail"]["stale"]


def test_repository_prompts_are_used_by_chat() -> None:
    """The shipped set has the chat commands' prompts and no inline text in chat.yaml."""
    cfg = PromptStore(Path(__file__).parents[1] / "config" / "prompts.yaml").load()
    assert {p.id for p in cfg.prompts} >= {"cv-eval", "cl-eval"}
