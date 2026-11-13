"""Spec 025 §4: the analyst's graph on fake models and a fake sandbox — no network, no database."""

import itertools
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.types import RetryPolicy
from pydantic import Field

from vacancy_aggregator.analyst.graph import GRAPH, Deps, build, recursion_limit
from vacancy_aggregator.analyst.lookup import Found
from vacancy_aggregator.analyst.models import ToolWriter
from vacancy_aggregator.analyst.sandbox import ExecutionError, Result
from vacancy_aggregator.config.models import AnalystSettings


class FakeModel(GenericFakeChatModel):
    """Scripted replies; tools are «bound» by remembering their names (structured output needs
    `bind_tools` too); the prompts it got are kept."""

    seen: list[list[BaseMessage]] = Field(default_factory=list)
    offered: list[list[str]] = Field(default_factory=list)

    def bind_tools(self, tools: Any, *, tool_choice: Any = None, **kwargs: Any) -> "FakeModel":
        names = [t["function"]["name"] if isinstance(t, dict) else str(t) for t in tools]
        self.offered.append(names)
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        self.seen.append(messages)
        return super()._generate(messages, *args, **kwargs)


def usage(inp: int, out: int) -> dict[str, int]:
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}


_ids = itertools.count(1)


def calls(*tools: tuple[str, dict[str, Any]], tokens: int = 100) -> AIMessage:
    """A turn of the model: these tool calls."""
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": f"c{next(_ids)}", "type": "tool_call"}
            for name, args in tools
        ],
        usage_metadata=usage(tokens, 10),
    )


def draft(sql: str | None = None, cannot: str | None = None, tokens: int = 100) -> AIMessage:
    if cannot is not None:
        return calls(("cannot_answer", {"reason": cannot}), tokens=tokens)
    return calls(("run_sql", {"reasoning": "так", "sql": sql}), tokens=tokens)


def look(*queries: tuple[str, str]) -> AIMessage:
    return calls(*(("lookup", {"dictionary": d, "query": q}) for d, q in queries))


def said(text: str = "Итог: 2.") -> AIMessage:
    return AIMessage(content=text, usage_metadata=usage(50, 5))


ROWS = Result(columns=["skill", "n"], rows=[["Python", 2], ["Go", 1]], truncated=False)
EMPTY = Result(columns=["skill", "n"], rows=[], truncated=False)


class Db:
    """The sandbox's stand-in: outcomes in order; remembers what it ran."""

    def __init__(self, *outcomes: Result | Exception) -> None:
        self.outcomes = list(outcomes)
        self.ran: list[tuple[str, frozenset[str]]] = []

    async def run(self, sql: str, views: frozenset[str]) -> Result:
        self.ran.append((sql, views))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class Dictionaries:
    """The lookups' stand-in: what was asked; `Москва` for places, nothing elsewhere."""

    def __init__(self, error: Exception | None = None) -> None:
        self.asked: list[tuple[str, str]] = []
        self.error = error

    async def lookup(self, dictionary: str, query: str) -> Found:
        self.asked.append((dictionary, query))
        if self.error:
            raise self.error
        if dictionary == "places":
            return Found(["place", "vacancies"], [["Москва", 12]], 1)
        return Found(["value", "vacancies"], [], 0)


def deps(
    writer: list[AIMessage],
    db: Db,
    answers: list[AIMessage] | None = None,
    dictionaries: Dictionaries | None = None,
    **limits: Any,
):
    sql_model = FakeModel(messages=iter(writer))
    answerer = FakeModel(messages=iter(answers or [said()]))

    async def describe() -> str:
        return "СХЕМА"

    d = Deps(
        sql_writer=ToolWriter(sql_model),
        answerer=answerer,
        run_sql=db.run,
        lookup=(dictionaries or Dictionaries()).lookup,
        describe=describe,
        limits=AnalystSettings(**limits),
    )
    return d, sql_model, answerer


async def run(d: Deps, question: str = "Какие навыки?", graph: Any = GRAPH) -> dict[str, Any]:
    return await graph.ainvoke(
        {"question": question, "dialog": [], "attempts": [], "lookups": [], "tokens": {}},
        context=d,
        config={"recursion_limit": recursion_limit(d.limits)},
    )


SQL = "select skill, count(*) n from analyst.vacancy_skills group by 1 order by 2 desc"


async def test_answer_first_time() -> None:
    db = Db(ROWS)
    d, writer, answerer = deps([draft(SQL)], db)
    events = []
    async for mode, chunk in GRAPH.astream(
        {"question": "Какие навыки?", "dialog": [], "attempts": [], "lookups": [], "tokens": {}},
        context=d,
        stream_mode=["custom", "updates"],
    ):
        events.append((mode, chunk))
    steps = [c["step"] for m, c in events if m == "custom"]
    assert steps == ["schema", "generate_sql", "execute", "answer"]
    final = await run(deps([draft(SQL)], Db(ROWS))[0])
    assert final["status"] == "done" and final["answer"] == "Итог: 2."
    assert final["sql"] == SQL and final["result"]["rows"] == [["Python", 2], ["Go", 1]]
    assert final["attempts"] == [
        {"n": 1, "sql": SQL, "reasoning": "так", "error": None, "rows": 2, "empty": False}
    ]
    assert final["tokens"] == {
        "generate_sql": {"input": 100, "output": 10},
        "answer": {"input": 50, "output": 5},
    }
    system = writer.seen[0][0].content
    assert "SELECT" in system and system.endswith("СХЕМА")  # the prompt, then the schema
    assert writer.offered == [["run_sql", "lookup", "cannot_answer"]]
    assert "Python | 2" in answerer.seen[0][1].content


async def test_check_error_is_fed_back() -> None:
    db = Db(ROWS)
    d, writer, _ = deps([draft("select * from cv_profile"), draft(SQL)], db)
    final = await run(d)
    assert final["status"] == "done"
    assert [a["error"] is not None for a in final["attempts"]] == [True, False]
    assert "нет таблицы cv_profile" in final["attempts"][0]["error"]
    assert len(db.ran) == 1  # the refused query never ran
    reply = writer.seen[1][-1]  # the error is the reply to the call
    assert (
        isinstance(reply, ToolMessage)
        and reply.tool_call_id == writer.seen[1][-2].tool_calls[0]["id"]
    )
    assert "нет таблицы cv_profile" in reply.content


async def test_execution_error_is_fed_back() -> None:
    db = Db(ExecutionError('column "skil" does not exist'), ROWS)
    d, writer, _ = deps([draft("select skil from analyst.vacancy_skills"), draft(SQL)], db)
    final = await run(d)
    assert final["status"] == "done" and len(final["attempts"]) == 2
    assert 'column "skil" does not exist' in writer.seen[1][-1].content


async def test_attempts_run_out() -> None:
    d, _, answerer = deps(
        [draft("delete from x"), draft("select pg_sleep(1)")], Db(), max_attempts=2
    )
    final = await run(d)
    assert final["status"] == "no_answer"
    assert "за 2 попыток" in final["reason"] and "pg_sleep" in final["reason"]
    assert answerer.seen == []  # no answer by guess


async def test_empty_result_retried_once() -> None:
    db = Db(EMPTY, EMPTY)
    d, writer, answerer = deps([draft(SQL + " limit 0"), draft(SQL), draft("never")], db)
    final = await run(d)
    assert final["status"] == "done" and len(final["attempts"]) == 2
    assert all(a["empty"] for a in final["attempts"])
    assert "Результат пуст" in writer.seen[1][-1].content
    assert "0 строк" in answerer.seen[0][1].content  # «nothing found», with the final SQL


async def test_cannot_answer() -> None:
    db = Db()
    d, _, answerer = deps([draft(cannot="в базе нет отзывов о компаниях")], db)
    final = await run(d)
    assert final["status"] == "no_answer" and "нет отзывов" in final["reason"]
    assert db.ran == [] and answerer.seen == []


async def test_token_budget() -> None:
    d, _, _ = deps(
        [draft("select * from nowhere", tokens=990), draft(SQL)], Db(), max_run_tokens=1000
    )
    final = await run(d)
    assert final["status"] == "no_answer" and "бюджет" in final["reason"]
    assert len(final["attempts"]) == 1


async def test_reply_without_tool_call_is_an_attempt() -> None:
    d, _, _ = deps(
        [AIMessage(content="SELECT 1", usage_metadata=usage(5, 5)), draft(SQL)], Db(ROWS)
    )
    final = await run(d)
    assert final["status"] == "done"
    assert final["attempts"][0]["error"].startswith("ответ без вызова инструмента")


async def test_match_views_reach_the_sandbox() -> None:
    db = Db(ROWS)
    sql = (
        "select v.title, m.score from analyst.vacancy_match m"
        " join vacancies v on v.id = m.vacancy_id"
    )
    await run(deps([draft(sql)], db)[0])
    assert db.ran == [(sql, frozenset({"vacancy_match"}))]


async def test_transient_provider_error_is_retried() -> None:
    class RateLimited(Exception):
        status_code = 429

    class Flaky:
        calls = 0

        async def ainvoke(self, messages: Any, tools: Any) -> Any:
            self.calls += 1
            if self.calls == 1:
                raise RateLimited("slow down")
            return draft(SQL)

    d, _, _ = deps([], Db(ROWS))
    d.sql_writer = Flaky()  # type: ignore[assignment]
    graph = build(RetryPolicy(max_attempts=2, initial_interval=0.01, retry_on=lambda e: True))
    final = await run(d, graph=graph)
    assert final["status"] == "done" and d.sql_writer.calls == 2  # type: ignore[attr-defined]

    class Broken:
        async def ainvoke(self, messages: Any, tools: Any) -> Any:
            raise PermissionError("invalid x-api-key")

    d.sql_writer = Broken()  # type: ignore[assignment]
    with pytest.raises(PermissionError):  # not transient: the run fails with the provider's error
        await run(d)


async def test_lookup_then_query() -> None:
    db, found = Db(ROWS), Dictionaries()
    d, writer, _ = deps(
        [look(("places", "moscow"), ("skills", "")), draft(SQL)], db, dictionaries=found
    )
    final = await run(d)
    assert final["status"] == "done" and len(final["attempts"]) == 1
    assert found.asked == [("places", "moscow"), ("skills", "")]
    assert [
        (r["n"], r["before_attempt"], r["dictionary"], r["total"]) for r in final["lookups"]
    ] == [
        (1, 1, "places", 1),
        (2, 1, "skills", 0),
    ]
    # the second call sees both results as replies to the calls
    replies = [m for m in writer.seen[1] if isinstance(m, ToolMessage)]
    assert len(replies) == 2 and "Москва | 12" in replies[0].content
    assert "ничего не найдено" in replies[1].content
    assert final["tokens"]["generate_sql"] == {"input": 200, "output": 20}


async def test_lookups_run_out() -> None:
    found = Dictionaries()
    d, writer, _ = deps(
        [look(("places", "a"), ("places", "b"), ("places", "c")), draft(SQL)],
        Db(ROWS),
        dictionaries=found,
        max_lookups=2,
    )
    final = await run(d)
    assert final["status"] == "done" and len(final["lookups"]) == 2
    assert found.asked == [("places", "a"), ("places", "b")]
    replies = [m.content for m in writer.seen[1] if isinstance(m, ToolMessage)]
    assert len(replies) == 3 and sum("лимит поисков" in r for r in replies) == 1  # the third
    # no lookups left: the tool is not offered
    assert writer.offered == [["run_sql", "lookup", "cannot_answer"], ["run_sql", "cannot_answer"]]


async def test_lookup_not_offered_is_an_attempt() -> None:
    d, writer, _ = deps([look(("places", "x")), draft(SQL)], Db(ROWS), max_lookups=0)
    final = await run(d)
    assert final["status"] == "done" and final["lookups"] == []
    assert "инструмента lookup сейчас нет" in final["attempts"][0]["error"]
    assert writer.offered[0] == ["run_sql", "cannot_answer"]


async def test_mixed_turn_runs_the_query() -> None:
    found = Dictionaries()
    d, _, _ = deps(
        [calls(("lookup", {"dictionary": "tags"}), ("run_sql", {"reasoning": "r", "sql": SQL}))],
        Db(ROWS),
        dictionaries=found,
    )
    final = await run(d)
    assert final["status"] == "done" and found.asked == [] and final["lookups"] == []
    skipped = [m.content for m in final["dialog"] if isinstance(m, ToolMessage)]
    assert skipped == ["не выполнено: в этом ходе уже есть run_sql"]


async def test_two_queries_in_a_turn() -> None:
    db = Db(ROWS, ROWS)
    sql2 = "select 1 from analyst.vacancies"
    d, _, _ = deps(
        [
            calls(
                ("run_sql", {"reasoning": "r", "sql": SQL}),
                ("run_sql", {"reasoning": "r", "sql": sql2}),
            )
        ],
        db,
    )
    final = await run(d)
    assert final["status"] == "done" and db.ran == [(SQL, frozenset())]  # the first one
    skipped = [m.content for m in final["dialog"] if isinstance(m, ToolMessage)]
    assert skipped == ["не выполнено: в одном ходе — один run_sql"]


async def test_broken_lookup_arguments_are_fed_back() -> None:
    d, writer, _ = deps(
        [look(("vacancies", "x")), draft(SQL)],
        Db(ROWS),  # no such dictionary
    )
    final = await run(d)
    assert final["status"] == "done"
    assert "не по схеме" in final["attempts"][0]["error"] and final["lookups"] == []
    assert "не по схеме" in writer.seen[1][-1].content


async def test_lookup_error_is_fed_back() -> None:
    from vacancy_aggregator.analyst.sandbox import ExecutionError as Failed

    d, writer, _ = deps(
        [look(("places", "x")), draft(SQL)], Db(ROWS), dictionaries=Dictionaries(Failed("timeout"))
    )
    final = await run(d)
    assert final["status"] == "done" and final["lookups"][0]["error"] == "timeout"
    assert "Ошибка поиска: timeout" in writer.seen[1][-1].content


async def test_lookup_from_text_with_auto() -> None:
    """Arguments as JSON in the text (tool_choice=auto): the reply is a plain message."""
    text = AIMessage(content='{"dictionary": "places", "query": "мск"}', usage_metadata=usage(5, 5))
    found = Dictionaries()
    d, writer, _ = deps([text, draft(SQL)], Db(ROWS), dictionaries=found)
    final = await run(d)
    assert final["status"] == "done" and found.asked == [("places", "мск")]
    assert not isinstance(writer.seen[1][-1], ToolMessage)
