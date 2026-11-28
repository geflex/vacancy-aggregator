"""Spec 026 §6–8: interview sessions through the API on a real Postgres and the real
checkpointer (schema `langgraph`), with fake models — no network."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_cv import REGISTRY_DATA
from test_interview_graph import Writer, g, q

from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.models import InterviewSession, InterviewTopic, Source, Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.interview import checkpoint, service
from vacancy_aggregator.interview.graph import Reference
from vacancy_aggregator.interview.prompts import DEFAULT_PROMPTS
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.llm.store import LlmStore

pytestmark = pytest.mark.db

LLM = """\
providers:
  - id: anthropic
    protocol: anthropic
interview_presets:
  - id: iv
    name: Haiku
    provider: anthropic
    model: claude-haiku-5-5
    prompts:
      grade: builtin.interview.grade
default_interview_preset: iv
"""


class Models:
    """What the sessions' graphs get: scripted questions, grades and references."""

    def __init__(self) -> None:
        self.asker = Writer()
        self.grader = Writer()
        self.explainer = Writer()

    def make(self, row: InterviewSession) -> service.Writers:
        return service.Writers(self.asker, self.grader, self.explainer)


@pytest.fixture
async def client(db: async_sessionmaker[AsyncSession], tmp_path: Path, database_url: str):
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import (
        get_session,
        get_session_factory,
        get_skill_store,
        get_store,
    )
    from vacancy_aggregator.api.routes.interview import get_interview_saver, get_interview_writers
    from vacancy_aggregator.llm.secrets import get_secret_store
    from vacancy_aggregator.llm.store import get_llm_store
    from vacancy_aggregator.skills import SkillStore

    (tmp_path / "settings.yaml").write_text(
        "keywords: [python]\ninterview:\n  questions: 3\n  max_per_topic: 2\n", encoding="utf-8"
    )
    config = ConfigStore(tmp_path / "settings.yaml")
    (tmp_path / "llm.yaml").write_text(LLM, encoding="utf-8")
    llm = LlmStore(tmp_path / "llm.yaml")
    secrets = SecretStore(tmp_path / "data" / "secrets.yaml")
    secrets.set("anthropic", "sk-test-123456")
    (tmp_path / "skills.yaml").write_text(yaml.safe_dump(REGISTRY_DATA), encoding="utf-8")
    skills = SkillStore(tmp_path / "skills.yaml")
    models = Models()

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_session_factory] = lambda: db
    app.dependency_overrides[get_store] = lambda: config
    app.dependency_overrides[get_llm_store] = lambda: llm
    app.dependency_overrides[get_secret_store] = lambda: secrets
    app.dependency_overrides[get_skill_store] = lambda: skills
    app.dependency_overrides[get_interview_saver] = lambda: lambda: checkpoint.saver(database_url)
    app.dependency_overrides[get_interview_writers] = lambda: models.make
    async with db.begin() as s:
        s.add(Source(id="hh", platform="hh", name="hh.ru"))
        await s.flush()
        position_sync.new_vacancy(
            s,
            Vacancy(
                id=1,
                source_id="hh",
                external_id="1",
                title="Senior Python",
                description_text="Платёжный сервис на FastAPI и PostgreSQL.",
                source_metadata={
                    "seniority": "senior",
                    "company": "Acme",
                    "skills": [
                        {"name": "postgres"},
                        {"name": "Redis", "optional": True},
                        {"name": "Английский язык"},
                    ],
                },
            ),
        )
        await position_sync.apply(s)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.models = models  # type: ignore[attr-defined]
        yield c


async def _events(client: httpx.AsyncClient, url: str, body: Any = None) -> list[dict[str, Any]]:
    async with client.stream("POST", url, json=body) as r:
        assert r.status_code == 200, await r.aread()
        return [json.loads(line) async for line in r.aiter_lines() if line]


async def test_session_through_the_api(client: httpx.AsyncClient, db) -> None:
    models: Models = client.models  # type: ignore[attr-defined]
    status = (await client.get("/api/interview")).json()
    assert status["available"] and status["default_preset"] == "iv" and status["questions"] == 3

    plan = (await client.get("/api/interview/vacancies/1/plan")).json()
    assert [(t["topic"], t["weight"], t["difficulty"]) for t in plan["topics"]] == [
        ("PostgreSQL", 1.0, 3),  # senior 4, no experience in an empty profile −1
        ("Redis", 0.5, 3),
    ]
    assert plan["seniority"] == "senior"

    models.asker.replies = [q("MVCC"), q("кэш"), q("VACUUM")]
    models.grader.replies = [g(4), g(1)]
    models.explainer.replies = [Reference(reference="Эталон")]
    events = await _events(client, "/api/interview/sessions", {"vacancy_id": 1, "mode": "exam"})
    sid = events[0]["session_id"]
    assert events[-1] == {"done": True, "state": "waiting", "status": "active"}
    question = next(e["question"] for e in events if "question" in e)
    assert (question["n"], question["topic"], question["subtopic"]) == (1, "PostgreSQL", "MVCC")
    assert any(e.get("waiting") == 1 for e in events)
    vacancy_prompt = models.asker.seen[0][1].content
    assert "Компания: Acme" in vacancy_prompt and "Платёжный сервис" in vacancy_prompt
    assert "Английский" not in vacancy_prompt  # not a skill

    detail = (await client.get(f"/api/interview/sessions/{sid}")).json()
    assert detail["state"] == "waiting" and detail["mode"] == "exam"
    assert detail["context"]["experience"] == {}  # profile_context none by default
    assert [a["answered_at"] for a in detail["answers"]] == [None]
    assert detail["prompts"]["grade"] == DEFAULT_PROMPTS["grade"]

    r = await client.post(f"/api/interview/sessions/{sid}/answer", json={"answer": "  "})
    assert r.status_code == 422
    events = await _events(client, f"/api/interview/sessions/{sid}/answer", {"answer": "MVCC"})
    assert next(e["grade"] for e in events if "grade" in e)["score"] == 4
    assert next(e["question"] for e in events if "question" in e)["topic"] == "Redis"
    # Questions by topic (§8.5): an exam still going keeps its grades to itself.
    pg = (await client.get("/api/interview/answers", params={"topic": "PostgreSQL"})).json()
    assert [(a["subtopic"], a["answer"], a["score"], a["reference"]) for a in pg] == [
        ("MVCC", "MVCC", None, "")
    ]
    assert pg[0]["session"] == {
        "id": sid,
        "created_at": pg[0]["session"]["created_at"],
        "kind": "vacancy",
        "vacancy_id": 1,
        "vacancy_title": "Senior Python",
        "mode": "exam",
        "status": "active",
    }
    events = await _events(client, f"/api/interview/sessions/{sid}/answer", {"answer": "TTL"})
    events = await _events(client, f"/api/interview/sessions/{sid}/answer", {"dont_know": True})
    summary = next(e for e in events if "summary" in e)
    assert summary["status"] == "done"
    assert events[-1] == {"done": True, "state": "finished", "status": "done"}
    by_topic = {t["topic"]: t for t in summary["summary"]["topics"]}
    assert by_topic["Redis"]["answers"] == 2 and by_topic["Redis"]["dont_know"] == 1
    assert by_topic["PostgreSQL"]["box"] == 2

    detail = (await client.get(f"/api/interview/sessions/{sid}")).json()
    assert detail["status"] == "done" and detail["state"] == "finished"
    assert [a["score"] for a in detail["answers"]] == [4, 1, 0]
    assert detail["answers"][2]["answer"] is None and detail["answers"][2]["reference"] == "Эталон"
    assert detail["tokens"]["ask"]["input"] == 300 and detail["answered"] == 3
    assert detail["tokens"]["ask"]["tries"] == 3 and "ms" in detail["tokens"]["ask"]
    # Usage of each question (§7.1): its question, its grade or «don't know».
    usage = [a["usage"] for a in detail["answers"]]
    assert [sorted(u) for u in usage] == [["ask", "grade"], ["ask", "grade"], ["ask", "dont_know"]]
    assert usage[0]["ask"]["input"] == 100 and usage[0]["grade"]["tries"] == 1
    listed = (await client.get("/api/interview/sessions")).json()
    assert next(x for x in listed if x["id"] == sid)["tokens"] == detail["tokens"]

    topics = (await client.get("/api/interview/topics")).json()
    assert {t["topic"]: (t["answers"], t["box"]) for t in topics} == {
        "PostgreSQL": (1, 2),
        "Redis": (2, 1),
    }
    redis = next(t for t in topics if t["topic"] == "Redis")
    assert redis["weak"] and redis["unlearned"] is False

    # The next session of a vacancy with Redis starts with it easier: it is weak.
    plan = (await client.get("/api/interview/vacancies/1/plan")).json()
    assert {t["topic"]: (t["difficulty"], t["weak"]) for t in plan["topics"]} == {
        "PostgreSQL": (3, False),
        "Redis": (2, True),
    }

    sessions = (await client.get("/api/interview/sessions?vacancy_id=1")).json()
    assert [(s["id"], s["answered"], s["avg_score"]) for s in sessions] == [(sid, 3, 1.67)]
    assert sessions[0]["topics"] == ["PostgreSQL", "Redis"]
    assert detail["topics"][0]["topic"] == "PostgreSQL"  # the full items in the session

    redis = (await client.get("/api/interview/answers", params={"topic": "Redis"})).json()
    assert [(a["subtopic"], a["score"], a["reference"]) for a in redis] == [
        ("VACUUM", 0, "Эталон"),  # newest first; the grades are shown once the exam is over
        ("кэш", 1, redis[1]["reference"]),
    ]
    assert (await client.get("/api/interview/answers", params={"topic": "Kafka"})).json() == []
    assert (await client.get("/api/interview/answers")).status_code == 422

    answer_id = detail["answers"][0]["id"]
    marked = await client.patch(
        f"/api/interview/answers/{answer_id}", json={"wrong_grade": True, "comment": "мягко"}
    )
    assert marked.json()["wrong_grade"] and marked.json()["wrong_comment"] == "мягко"

    # Deleting the session recomputes its topics: none left.
    assert (await client.delete(f"/api/interview/sessions/{sid}")).status_code == 204
    assert (await client.get("/api/interview/topics")).json() == []


async def test_review_session_and_early_finish(client: httpx.AsyncClient, db) -> None:
    models: Models = client.models  # type: ignore[attr-defined]
    r = await client.post("/api/interview/sessions", json={})
    assert r.status_code == 422 and "повторять пока нечего" in r.json()["detail"]

    models.asker.replies = [q("MVCC")]
    events = await _events(client, "/api/interview/sessions", {"vacancy_id": 1})
    sid = events[0]["session_id"]
    events = await _events(client, f"/api/interview/sessions/{sid}/finish")
    assert next(e for e in events if "summary" in e)["status"] == "stopped"
    detail = (await client.get(f"/api/interview/sessions/{sid}")).json()
    assert detail["status"] == "stopped" and detail["answers"] == []  # the open question went

    # A topic answered in a finished session is due for review after its interval.
    models.asker.replies = [q("кэш")]
    models.grader.replies = [g(0)]
    events = await _events(
        client, "/api/interview/sessions", {"vacancy_id": 1, "topics": ["Redis"]}
    )
    sid2 = events[0]["session_id"]
    await _events(client, f"/api/interview/sessions/{sid2}/answer", {"answer": "не помню"})
    await _events(client, f"/api/interview/sessions/{sid2}/finish")
    async with db.begin() as s:  # move the review date to the past
        await s.execute(update(InterviewTopic).values(due_at=InterviewTopic.due_at - _days(2)))
    assert (await client.get("/api/interview")).json()["due_topics"] == 1

    models.asker.replies = [q("TTL"), q("eviction")]
    events = await _events(client, "/api/interview/sessions", {})
    sid3 = events[0]["session_id"]
    detail = (await client.get(f"/api/interview/sessions/{sid3}")).json()
    assert detail["kind"] == "review" and detail["questions"] == 2  # review_per_topic
    assert detail["context"]["vacancy"] is None
    assert detail["context"]["history"] == {"Redis": ["кэш"]}
    assert detail["answers"][0]["difficulty"] == 2  # the topic's last difficulty
    assert "- кэш" in models.asker.seen[-1][1].content


async def test_failed_step_continues(client: httpx.AsyncClient) -> None:
    models: Models = client.models  # type: ignore[attr-defined]

    class Down(Writer):
        async def ainvoke(self, messages: Any) -> dict[str, Any]:
            raise RuntimeError("503 overloaded")

    models.asker = Down()
    events = await _events(client, "/api/interview/sessions", {"vacancy_id": 1})
    sid = events[0]["session_id"]
    assert any("503 overloaded" in e.get("error", "") for e in events)
    detail = (await client.get(f"/api/interview/sessions/{sid}")).json()
    assert detail["status"] == "active" and detail["state"] == "pending"

    models.asker = Writer(q("MVCC"))
    events = await _events(client, f"/api/interview/sessions/{sid}/continue")
    assert next(e["question"] for e in events if "question" in e)["subtopic"] == "MVCC"
    # Continuing a waiting session asks nothing new.
    events = await _events(client, f"/api/interview/sessions/{sid}/continue")
    assert events == [{"done": True, "state": "waiting", "status": "active"}]


async def test_abandoned_sessions(client: httpx.AsyncClient, db) -> None:
    models: Models = client.models  # type: ignore[attr-defined]
    models.asker.replies = [q("MVCC")]
    events = await _events(client, "/api/interview/sessions", {"vacancy_id": 1})
    sid = events[0]["session_id"]
    async with db.begin() as s:
        await s.execute(
            update(InterviewSession).values(updated_at=InterviewSession.updated_at - _days(31))
        )
    sessions = (await client.get("/api/interview/sessions")).json()
    assert sessions[0]["status"] == "abandoned"
    async with db() as s:
        row = (await s.scalars(select(InterviewSession).where(InterviewSession.id == sid))).one()
        assert row.finished_at is not None
    detail = (await client.get(f"/api/interview/sessions/{sid}")).json()
    assert detail["state"] == "finished"
    events = await _events(client, f"/api/interview/sessions/{sid}/answer", {"answer": "x"})
    assert events == [{"done": True, "state": "finished", "status": "abandoned"}]


async def test_llm_config_keeps_interview_presets(client: httpx.AsyncClient) -> None:
    config = (await client.get("/api/llm")).json()
    assert [p["id"] for p in config["interview_presets"]] == ["iv"]
    # a form that does not send them leaves them as they are
    body = {k: config[k] for k in ("providers", "presets", "default_preset", "version")}
    saved = (await client.put("/api/llm", json=body)).json()
    assert [p["id"] for p in saved["interview_presets"]] == ["iv"]
    body = {
        **body,
        "version": saved["version"],
        "interview_presets": [{"id": "b", "provider": "anthropic", "model": "m"}],
        "default_interview_preset": "b",
    }
    saved = (await client.put("/api/llm", json=body)).json()
    assert [p["id"] for p in saved["interview_presets"]] == ["b"]
    assert saved["default_interview_preset"] == "b"


def _days(n: int) -> Any:
    from datetime import timedelta

    return timedelta(days=n)


async def test_session_keeps_memory_and_extra(client: httpx.AsyncClient) -> None:
    """Spec 053 §4.3: the documents are fixed in the session's context when it is made."""
    doc = (await client.get("/api/llm-context")).json()
    body = {
        "memory": "не упоминать текущего работодателя",
        "memory_enabled": True,
        "profile_extra": "Пет-проект: телеграм-бот",
        "usage": doc["usage"],
        "version": doc["version"],
    }
    assert (await client.put("/api/llm-context", json=body)).status_code == 200
    models: Models = client.models  # type: ignore[attr-defined]
    models.asker.replies = [q("MVCC"), q("кэш")]
    events = await _events(client, "/api/interview/sessions", {"vacancy_id": 1})
    sid = events[0]["session_id"]
    detail = (await client.get(f"/api/interview/sessions/{sid}")).json()
    assert detail["context"]["memory"] == "не упоминать текущего работодателя"
    assert detail["context"]["profile_extra"] == "Пет-проект: телеграм-бот"
    prompt = models.asker.seen[0][1].content
    assert "<memory>" in prompt and "<profile-extra>" in prompt

    # A later edit changes nothing in the session, but the next one reads the new text.
    changed = {
        **body,
        "memory": "другие инструкции",
        "profile_extra": "",
        "version": (await client.get("/api/llm-context")).json()["version"],
    }
    assert (await client.put("/api/llm-context", json=changed)).status_code == 200
    detail = (await client.get(f"/api/interview/sessions/{sid}")).json()
    assert detail["context"]["memory"] == "не упоминать текущего работодателя"
    assert detail["context"]["profile_extra"] == "Пет-проект: телеграм-бот"
    events = await _events(client, "/api/interview/sessions", {"vacancy_id": 1})
    next_detail = (await client.get(f"/api/interview/sessions/{events[0]['session_id']}")).json()
    assert next_detail["context"]["memory"] == "другие инструкции"
    assert next_detail["context"]["profile_extra"] is None
