"""Spec 025 §7–8: the analyst's API, stream, journal and stop — a fake model, a real Postgres."""

import asyncio
import json
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_analyst_graph import FakeModel, draft, look, said

from vacancy_aggregator.analyst import service
from vacancy_aggregator.analyst.graph import DEFAULT_PROMPTS
from vacancy_aggregator.analyst.models import ToolWriter
from vacancy_aggregator.analyst.sandbox import Sandbox
from vacancy_aggregator.config.env import EnvSettings
from vacancy_aggregator.config.models import parse_duration
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.models import AnalystRun, Source, Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.llm.store import LlmStore
from vacancy_aggregator.skills.registry import Registry

pytestmark = pytest.mark.db

LLM = """\
providers:
  - id: anthropic
    protocol: anthropic
presets:
  - id: letter
    provider: anthropic
    model: claude-sonnet-5-5
analyst_presets:
  - id: an
    name: Haiku
    provider: anthropic
    model: claude-haiku-5-5
    prompts:
      answer: builtin.analyst.answer
default_analyst_preset: an
"""
SQL = "select platform, count(*) n from analyst.vacancies group by 1 order by 2 desc"


class Script:
    """The models a run gets: scripted drafts and answers."""

    def __init__(self) -> None:
        self.writer: list[AIMessage] = []
        self.answers: list[AIMessage] = []
        self.answerer: FakeModel | None = None


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch, database_url: str) -> Script:
    s = Script()
    admin = (
        make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    )

    def chat_model(provider: Any, key: str, preset: Any) -> FakeModel:
        s.answerer = FakeModel(messages=iter(s.answers))
        return s.answerer

    def tool_writer(model: Any) -> ToolWriter:
        return ToolWriter(FakeModel(messages=iter(s.writer)))

    def make_sandbox(prepared: service.Prepared) -> Sandbox:
        async def connect() -> asyncpg.Connection:
            conn = await asyncpg.connect(admin)
            await conn.execute("SET ROLE va_analyst")  # no password on the shared role
            return conn

        return Sandbox(
            connect, timeout=parse_duration(prepared.limits.statement_timeout), row_limit=50
        )

    monkeypatch.setattr(service, "chat_model", chat_model)
    monkeypatch.setattr(service, "ToolWriter", tool_writer)
    monkeypatch.setattr(service, "make_sandbox", make_sandbox)
    return s


@pytest.fixture
async def client(
    db: async_sessionmaker[AsyncSession], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import get_session, get_session_factory, get_store
    from vacancy_aggregator.api.routes import analyst as routes
    from vacancy_aggregator.llm.secrets import get_secret_store
    from vacancy_aggregator.llm.store import get_llm_store

    (tmp_path / "settings.yaml").write_text("keywords: [python]\n", encoding="utf-8")
    config = ConfigStore(tmp_path / "settings.yaml")
    (tmp_path / "llm.yaml").write_text(LLM, encoding="utf-8")
    llm = LlmStore(tmp_path / "llm.yaml")
    secrets = SecretStore(tmp_path / "data" / "secrets.yaml")
    secrets.set("anthropic", "sk-test-123456")
    env = EnvSettings(VA_ANALYST_DB_PASSWORD="pw")  # type: ignore[call-arg]
    monkeypatch.setattr(routes, "get_env", lambda: env)

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_session_factory] = lambda: db
    app.dependency_overrides[get_store] = lambda: config
    app.dependency_overrides[get_llm_store] = lambda: llm
    app.dependency_overrides[get_secret_store] = lambda: secrets
    async with db.begin() as s:
        s.add(Source(id="hh", platform="hh", name="hh.ru"))
        await s.flush()
        for i in range(3):
            position_sync.new_vacancy(
                s, Vacancy(source_id="hh", external_id=str(i), title=f"Dev {i}")
            )
        await position_sync.apply(s)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.env = env  # type: ignore[attr-defined]
        c.llm_path = tmp_path / "llm.yaml"  # type: ignore[attr-defined]
        yield c


async def _events(client: httpx.AsyncClient, question: str) -> list[dict[str, Any]]:
    async with client.stream("POST", "/api/analyst/runs", json={"question": question}) as r:
        assert r.status_code == 200, await r.aread()
        return [json.loads(line) async for line in r.aiter_lines() if line]


async def test_status(client: httpx.AsyncClient) -> None:
    r = (await client.get("/api/analyst")).json()
    assert r == {
        "available": True,
        "reason": None,
        "presets": [{"id": "an", "title": "Haiku"}],
        "default_preset": "an",
    }
    client.env.analyst_db_password = None  # type: ignore[attr-defined]
    r = (await client.get("/api/analyst")).json()
    assert not r["available"] and "VA_ANALYST_DB_PASSWORD" in r["reason"]
    r = await client.post("/api/analyst/runs", json={"question": "сколько?"})
    assert r.status_code == 409 and "VA_ANALYST_DB_PASSWORD" in r.json()["detail"]


async def test_run_stream_and_journal(client: httpx.AsyncClient, script: Script) -> None:
    script.writer = [draft("select * from cv_profile"), draft(SQL)]
    script.answers = [said("Все три — с hh.")]
    events = await _events(client, "Сколько вакансий по площадкам?")
    run_id = events[0]["run_id"]
    steps = [e["step"] for e in events if "step" in e]
    assert steps == ["schema", "generate_sql", "generate_sql", "execute", "answer"]
    attempts = [e["attempt"] for e in events if "attempt" in e]
    assert "нет таблицы cv_profile" in attempts[0]["error"] and attempts[1]["rows"] == 1
    final = next(e for e in events if "answer" in e)
    assert final["result"]["rows"] == [["hh", 3]] and final["sql"] == SQL
    done = events[-1]
    assert done["done"] and done["status"] == "done"
    assert done["tokens"]["input"] == 100 + 100 + 50
    # the preset's own prompt for «answer», the built-in one for «generate_sql»
    assert script.answerer is not None
    assert script.answerer.seen[0][0].content == DEFAULT_PROMPTS["answer"]

    page = (await client.get("/api/analyst/runs")).json()
    assert [r["id"] for r in page["items"]] == [run_id] and page["next_before"] is None
    run = (await client.get(f"/api/analyst/runs/{run_id}")).json()
    assert run["status"] == "done" and run["answer"] == "Все три — с hh."
    assert len(run["attempts"]) == 2 and run["result"]["columns"] == ["platform", "n"]
    assert run["prompts"]["answer"] == DEFAULT_PROMPTS["answer"]
    assert "SELECT" in run["prompts"]["generate_sql"]
    assert run["tokens"]["generate_sql"] == {"input": 200, "output": 20}
    marked = await client.patch(f"/api/analyst/runs/{run_id}", json={"wrong": True, "comment": "x"})
    assert marked.json()["wrong"] and marked.json()["wrong_comment"] == "x"
    assert (await client.get("/api/analyst/runs/999999")).status_code == 404


async def test_no_answer_is_saved(client: httpx.AsyncClient, script: Script) -> None:
    script.writer = [draft(cannot="нет данных об отзывах")]
    events = await _events(client, "Какие отзывы у компании?")
    assert any("нет данных об отзывах" in (e.get("no_answer") or "") for e in events)
    run = (await client.get(f"/api/analyst/runs/{events[0]['run_id']}")).json()
    assert run["status"] == "no_answer" and "нет данных об отзывах" in run["answer"]


async def test_stop(db: async_sessionmaker[AsyncSession], script: Script, tmp_path: Path) -> None:
    class Slow(FakeModel):
        async def _agenerate(self, *args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(30)

    script.writer = [draft(SQL), draft(SQL)]  # no vacancies: an empty result is tried twice
    secrets = SecretStore(tmp_path / "secrets.yaml")
    secrets.set("anthropic", "sk-test-123456")
    llm_path = tmp_path / "llm.yaml"
    llm_path.write_text(LLM, encoding="utf-8")
    env = EnvSettings(VA_ANALYST_DB_PASSWORD="pw")  # type: ignore[call-arg]
    prepared = service.prepare(
        LlmStore(llm_path).load(), secrets, env, settings_of(tmp_path).analyst, None
    )

    def slow_answer(deps: Any) -> Any:
        deps.answerer = Slow(messages=iter([]))
        return deps

    stream = service.run_stream(db, prepared, "долго?", Registry.empty(), deps_override=slow_answer)
    events = []
    async for event in stream:
        events.append(event)
        if event.get("step") == "answer":
            assert service.stop(events[0]["run_id"])
    assert events[-1]["status"] == "stopped", events
    async with db() as s:
        row = await s.get(AnalystRun, events[0]["run_id"])
        assert row is not None and row.status == "stopped" and len(row.attempts) == 2
    assert not service.stop(events[0]["run_id"])  # no longer running


def settings_of(tmp_path: Path) -> Any:
    path = tmp_path / "settings.yaml"
    path.write_text("keywords: [python]\n", encoding="utf-8")
    return ConfigStore(path).settings


async def test_llm_config_keeps_analyst_presets(client: httpx.AsyncClient) -> None:
    config = (await client.get("/api/llm")).json()
    assert [p["id"] for p in config["analyst_presets"]] == ["an"]
    # a form of the cover-letter presets sends no analyst fields: they stay as they are
    body = {k: config[k] for k in ("providers", "presets", "default_preset", "version")}
    saved = (await client.put("/api/llm", json=body)).json()
    assert [p["id"] for p in saved["analyst_presets"]] == ["an"]
    assert saved["default_analyst_preset"] == "an"
    # sent — replaced
    body = {
        **body,
        "version": saved["version"],
        "analyst_presets": [{"id": "b", "provider": "anthropic", "model": "m"}],
        "default_analyst_preset": "b",
    }
    saved = (await client.put("/api/llm", json=body)).json()
    assert [p["id"] for p in saved["analyst_presets"]] == ["b"]
    assert "analyst_presets" in client.llm_path.read_text(encoding="utf-8")  # type: ignore[attr-defined]


async def test_lookups_are_streamed_and_saved(client: httpx.AsyncClient, script: Script) -> None:
    script.writer = [look(("skills", "py"), ("places", "")), draft(SQL)]
    script.answers = [said("Одна площадка.")]
    response = await client.post("/api/analyst/runs", json={"question": "Сколько?"})
    events = [json.loads(line) for line in response.text.splitlines()]
    lookups = [e["lookup"] for e in events if "lookup" in e]
    assert [(f["dictionary"], f["query"], f["before_attempt"]) for f in lookups] == [
        ("skills", "py", 1),
        ("places", "", 1),
    ]
    assert {"step": "lookup"} in events
    run_id = next(e["run_id"] for e in events if "run_id" in e)
    run = (await client.get(f"/api/analyst/runs/{run_id}")).json()
    assert run["status"] == "done" and len(run["lookups"]) == 2 and len(run["attempts"]) == 1
