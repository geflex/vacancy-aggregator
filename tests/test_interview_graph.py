"""Spec 026 §4: the interview graph on fake writers and an in-memory checkpointer — no network,
no database. The pause for the answer is `interrupt()`; each run goes to the next question."""

from dataclasses import replace
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, RetryPolicy

from vacancy_aggregator.config.models import InterviewSettings
from vacancy_aggregator.interview.graph import (
    RECURSION_LIMIT,
    AskedItem,
    Deps,
    Grade,
    Graded,
    InvalidOutput,
    PlanData,
    Question,
    Reference,
    build,
)
from vacancy_aggregator.interview.topics import Planned

NO_RETRY = RetryPolicy(max_attempts=1)


class Writer:
    """Scripted structured replies (None — off the schema); the messages it got are kept."""

    def __init__(self, *replies: Any, tokens: int = 100) -> None:
        self.replies = list(replies)
        self.seen: list[list[Any]] = []
        self.tokens = tokens

    async def ainvoke(self, messages: Any) -> dict[str, Any]:
        self.seen.append(messages)
        reply = self.replies.pop(0)
        raw = AIMessage(
            content="",
            usage_metadata={
                "input_tokens": self.tokens,
                "output_tokens": 10,
                "total_tokens": self.tokens + 10,
            },
        )
        if reply is None:
            return {"raw": raw, "parsed": None, "parsing_error": "нет вызова"}
        return {"raw": raw, "parsed": reply, "parsing_error": None}


def q(subtopic: str, text: str = "Вопрос?") -> Question:
    return Question(subtopic=subtopic, question=text)


def g(score: int) -> Grade:
    return Grade(correct="верно", missing=["деталь", " "], reference="эталон", score=score)


class Session:
    """The callbacks' stand-in: what the service would write into the tables."""

    def __init__(self, plan: list[Planned], questions: int = 3, **limits: Any) -> None:
        self.data = PlanData(
            plan=plan,
            questions=questions,
            per_topic=2,
            vacancy="Senior Python в финтех",
            experience={"PostgreSQL": "PostgreSQL: 3 года"},
            history={"PostgreSQL": ["индексы"]},
        )
        self.questions: list[AskedItem] = []
        self.usage: list[dict[str, int]] = []  # the `ask` of every saved question
        self.grades: list[Graded] = []
        self.finished: tuple[str, str | None] | None = None
        self.limits = InterviewSettings(**limits)

    async def plan(self) -> PlanData:
        return self.data

    async def save_question(self, item: AskedItem, usage: dict[str, int]) -> None:
        self.questions.append(item)
        self.usage.append(usage)

    async def save_grade(self, graded: Graded) -> None:
        self.grades.append(graded)

    async def finish(self, status: str, reason: str | None) -> dict[str, Any]:
        self.finished = (status, reason)
        return {"status": status}

    def deps(self, asker: Writer, grader: Writer, explainer: Writer | None = None) -> Deps:
        return Deps(
            asker=asker,
            grader=grader,
            explainer=explainer or Writer(),
            plan=self.plan,
            save_question=self.save_question,
            save_grade=self.save_grade,
            finish=self.finish,
            limits=self.limits,
        )


CONFIG = {"configurable": {"thread_id": "t1"}, "recursion_limit": RECURSION_LIMIT}


async def step(graph: Any, deps: Deps, value: Any) -> dict[str, Any]:
    out: dict[str, Any] = await graph.ainvoke(value, context=deps, config=CONFIG)
    return out


PLAN = [Planned("PostgreSQL", 1.0, 3), Planned("Redis", 0.5, 2)]


async def test_question_pause_answer_grade() -> None:
    s = Session(PLAN, questions=3)
    asker = Writer(q("MVCC"), q("кэш"), q("VACUUM"))
    grader = Writer(g(4), g(0))
    explainer = Writer(Reference(reference="Так-то"))
    deps = s.deps(asker, grader, explainer)
    graph = build(NO_RETRY, InMemorySaver())

    out = await step(graph, deps, {"session_id": 1, "tokens": {}})
    assert "__interrupt__" in out and out["__interrupt__"][0].value == {"n": 1}
    assert [(i["topic"], i["difficulty"], i["subtopic"]) for i in s.questions] == [
        ("PostgreSQL", 3, "MVCC")
    ]
    prompt = asker.seen[0][1].content
    assert "Сложность: 3 из 5" in prompt
    assert "- индексы" in prompt  # subtopics of the last sessions
    assert "<experience>\nPostgreSQL: 3 года\n</experience>" in prompt
    assert "<vacancy>\nSenior Python в финтех\n</vacancy>" in prompt

    out = await step(graph, deps, Command(resume={"answer": "Версии строк"}))
    assert s.grades[0]["score"] == 4 and s.grades[0]["missing"] == ["деталь"]
    assert "<answer>\nВерсии строк\n</answer>" in grader.seen[0][1].content
    assert [i["topic"] for i in s.questions] == ["PostgreSQL", "Redis"]  # every topic once first

    out = await step(graph, deps, Command(resume={"answer": "не помню"}))
    # Redis got 0, PostgreSQL 4: the worst of the session again, one level easier.
    assert (s.questions[2]["topic"], s.questions[2]["difficulty"]) == ("Redis", 1)
    assert "- кэш" in asker.seen[2][1].content  # not to repeat the session's subtopic

    out = await step(graph, deps, Command(resume={"dont_know": True}))
    usage = s.grades[2].pop("usage")
    assert s.grades[2] == {
        "n": 3,
        "answer": None,
        "score": 0,
        "correct": "",
        "missing": [],
        "reference": "Так-то",
    }
    assert "__interrupt__" not in out
    assert s.finished == ("done", None) and out["status"] == "done"
    # Usage of a question's steps (§7.1): tokens, the calls, their time.
    assert {k: v for k, v in usage["dont_know"].items() if k != "ms"} == {
        "input": 100,
        "output": 10,
        "tries": 1,
    }
    assert usage["dont_know"]["ms"] >= 0
    assert s.grades[0]["usage"]["grade"]["tries"] == 1
    assert [u["input"] for u in s.usage] == [100, 100, 100]
    # The session's usage sums the steps' calls.
    assert {k: out["tokens"]["ask"][k] for k in ("input", "output", "tries")} == {
        "input": 300,
        "output": 30,
        "tries": 3,
    }
    assert out["tokens"]["dont_know"]["input"] == 100 and "ms" in out["tokens"]["dont_know"]


async def test_memory_and_extra_are_only_in_the_question() -> None:
    """Spec 053 §4.3: the extra facts and the memory go to `ask`, never to `grade`."""
    s = Session(PLAN, questions=2)
    s.data = replace(
        s.data,
        memory="не упоминать текущего работодателя",
        profile_extra="Пет-проект: телеграм-бот",
    )
    asker = Writer(q("MVCC"), q("кэш"))
    grader = Writer(g(3))
    deps = s.deps(asker, grader)
    graph = build(NO_RETRY, InMemorySaver())
    await step(graph, deps, {"session_id": 1, "tokens": {}})
    prompt = asker.seen[0][1].content
    order = [
        prompt.index("<experience>"),
        prompt.index("<vacancy>"),
        prompt.index("<profile-extra>"),
        prompt.index("<memory>"),
    ]
    assert order == sorted(order)
    assert "телеграм-бот" in prompt and "не упоминать" in prompt
    assert "формат вопросов и оценки не меняются" in prompt

    await step(graph, deps, Command(resume={"answer": "Версии строк"}))
    graded = grader.seen[0][1].content
    assert "телеграм-бот" not in graded and "не упоминать" not in graded


async def test_finish_early() -> None:
    s = Session(PLAN, questions=5)
    deps = s.deps(Writer(q("MVCC")), Writer())
    graph = build(NO_RETRY, InMemorySaver())
    await step(graph, deps, {"session_id": 1, "tokens": {}})
    out = await step(graph, deps, Command(resume={"finish": True}))
    assert s.finished == ("stopped", "завершена досрочно") and out["status"] == "stopped"
    assert s.grades == []


async def test_token_budget_stops() -> None:
    s = Session(PLAN, questions=5, max_session_tokens=1000)
    deps = s.deps(Writer(q("MVCC"), tokens=990), Writer(g(3)))
    graph = build(NO_RETRY, InMemorySaver())
    await step(graph, deps, {"session_id": 1, "tokens": {}})
    await step(graph, deps, Command(resume={"answer": "да"}))
    assert s.finished == ("stopped", "прервано по бюджету токенов")
    assert len(s.questions) == 1 and len(s.grades) == 1


async def test_off_schema_reply_is_asked_again() -> None:
    s = Session(PLAN, questions=1)
    asker = Writer(None, q("MVCC"))
    deps = s.deps(asker, Writer())
    graph = build(NO_RETRY, InMemorySaver())
    await step(graph, deps, {"session_id": 1, "tokens": {}})
    assert len(asker.seen) == 2 and s.questions[0]["subtopic"] == "MVCC"
    assert (await graph.aget_state(CONFIG)).values["tokens"]["ask"]["input"] == 200
    assert s.usage[0]["input"] == 200 and s.usage[0]["tries"] == 2  # both calls: the question's

    s2 = Session(PLAN, questions=1)
    graph2 = build(NO_RETRY, InMemorySaver())
    with pytest.raises(InvalidOutput):
        await step(graph2, s2.deps(Writer(None, None, None), Writer()), {"session_id": 1})


async def test_failed_step_goes_on_from_the_checkpoint() -> None:
    """A provider error leaves the session where it was: running the graph with `None` repeats
    the failed step (the «Повторить» button)."""
    s = Session(PLAN, questions=2)

    class Flaky(Writer):
        async def ainvoke(self, messages: Any) -> dict[str, Any]:
            if not self.seen:
                self.seen.append(messages)
                raise RuntimeError("503")
            return await super().ainvoke(messages)

    grader = Flaky(g(3))
    deps = s.deps(Writer(q("MVCC"), q("кэш")), grader)
    graph = build(NO_RETRY, InMemorySaver())
    await step(graph, deps, {"session_id": 1, "tokens": {}})
    with pytest.raises(RuntimeError):
        await step(graph, deps, Command(resume={"answer": "да"}))
    state = await graph.aget_state(CONFIG)
    assert state.next == ("grade",) and s.grades == []
    out = await step(graph, deps, None)
    assert s.grades[0]["score"] == 3 and out["__interrupt__"][0].value == {"n": 2}


async def test_empty_plan_finishes_at_once() -> None:
    s = Session([], questions=3)
    out = await step(
        build(NO_RETRY, InMemorySaver()), s.deps(Writer(), Writer()), {"session_id": 1}
    )
    assert s.finished == ("done", None) and "__interrupt__" not in out
