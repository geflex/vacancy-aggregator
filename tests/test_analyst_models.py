"""Spec 025 §6: models from a preset, the required tool call and thinking models — no network."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from vacancy_aggregator.analyst import models
from vacancy_aggregator.analyst.models import (
    StructuredWriter,
    ToolWriter,
    create_structured_writer,
    parse_free,
    refuses_forced_tool,
)
from vacancy_aggregator.analyst.tools import Lookup, RunSql, parse_calls, tool_specs


class Refused(Exception):
    status_code = 400


THINKING = Refused(
    "Error code: 400 - {'error': {'message': \"tool_choice 'specified' is incompatible with"
    ' thinking enabled"}}'
)
TOOLS = tool_specs(["run_sql", "cannot_answer"])


class Bound:
    def __init__(self, model: "Model", choice: str) -> None:
        self.model, self.choice = model, choice

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.model.choices.append(self.choice)
        if self.choice == "any" and self.model.refuse:
            raise self.model.refuse
        return self.model.replies.pop(0)


class Model:
    """A chat model's stand-in: refuses `tool_choice="any"` with `refuse`; remembers choices."""

    def __init__(self, *replies: AIMessage, refuse: Exception | None = None, name: str = "m"):
        self.replies, self.refuse, self.model_name = list(replies), refuse, name
        self.openai_api_base = "https://api.moonshot.ai/v1"
        self.choices: list[str] = []

    def bind_tools(self, tools: Any, *, tool_choice: str) -> Bound:
        assert [t["function"]["name"] for t in tools] == ["run_sql", "cannot_answer"]
        return Bound(self, tool_choice)


def call(name: str, args: dict[str, Any], call_id: str = "1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "_AUTO_TOOL_CHOICE", set())


async def test_required_call_falls_back_to_auto_and_remembers() -> None:
    first = call("run_sql", {"reasoning": "r", "sql": "select 2"})
    model = Model(first, call("run_sql", {"reasoning": "r", "sql": "select 3"}), refuse=THINKING)
    assert await ToolWriter(model).ainvoke([], TOOLS) is first  # type: ignore[arg-type]
    assert model.choices == ["any", "auto"]
    # another run with the same model: straight to auto
    await ToolWriter(model).ainvoke([], TOOLS)  # type: ignore[arg-type]
    assert model.choices == ["any", "auto", "auto"]


async def test_required_call_works_and_other_errors_are_raised() -> None:
    model = Model(call("run_sql", {"reasoning": "r", "sql": "select 1"}))
    await ToolWriter(model).ainvoke([], TOOLS)  # type: ignore[arg-type]
    assert model.choices == ["any"]
    for error in (Refused("Error code: 400 - max_tokens too large"), PermissionError("401")):
        with pytest.raises(type(error)):
            await ToolWriter(Model(refuse=error, name=str(error))).ainvoke([], TOOLS)  # type: ignore[arg-type]
    assert not refuses_forced_tool(PermissionError("tool_choice"))  # not a 400


def test_tool_writer_key_for_openai_compatible() -> None:
    model = ChatOpenAI(model="kimi-k3.1-pro", api_key="k", base_url="https://api.moonshot.ai/v1")  # type: ignore[arg-type]
    assert ToolWriter(model).key == ("https://api.moonshot.ai/v1", "kimi-k3.1-pro")


OFFERED = ["run_sql", "lookup", "cannot_answer"]


def test_parse_calls() -> None:
    message = AIMessage(
        content="",
        tool_calls=[
            {"name": "lookup", "args": {"dictionary": "places", "query": "мск"}, "id": "a"},
            {"name": "lookup", "args": {"dictionary": "cities"}, "id": "b"},
            {"name": "drop_table", "args": {}, "id": "c"},
        ],
        invalid_tool_calls=[{"name": "run_sql", "args": "{", "id": "d", "error": "bad json"}],
    )
    first, broken, unknown, invalid = parse_calls(message, OFFERED)
    assert isinstance(first.args, Lookup) and first.args.query == "мск" and first.id == "a"
    assert broken.args is None and "не по схеме" in (broken.error or "") and broken.id == "b"
    assert unknown.name == "drop_table" and "сейчас нет" in (unknown.error or "")
    assert invalid.name == "run_sql" and invalid.id == "d" and "bad json" in (invalid.error or "")
    # a tool not offered right now (no lookups left)
    (late,) = parse_calls(call("lookup", {"dictionary": "tags"}), ["run_sql", "cannot_answer"])
    assert late.args is None and "инструмента lookup сейчас нет" in (late.error or "")


def test_parse_calls_from_text() -> None:
    text = AIMessage(content='Вот:\n```json\n{"reasoning": "r", "sql": "select 4"}\n```')
    (sql,) = parse_calls(text, OFFERED)
    assert isinstance(sql.args, RunSql) and sql.args.sql == "select 4" and sql.id is None
    (reason,) = parse_calls(AIMessage(content='{"reason": "нет данных"}'), OFFERED)
    assert reason.name == "cannot_answer"
    assert parse_calls(AIMessage(content="SELECT 1"), OFFERED) == []
    assert parse_calls(AIMessage(content='{"foo": 1}'), OFFERED) == []


# The structured writer stays for the interview's steps (spec 026).


class Question(BaseModel):
    question: str


class Forced:
    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.calls = error, 0

    async def ainvoke(self, messages: Any) -> Any:
        self.calls += 1
        if self.error:
            raise self.error
        return {"raw": AIMessage(content=""), "parsed": Question(question="f")}


class Free:
    def __init__(self, *replies: AIMessage) -> None:
        self.replies, self.calls = list(replies), 0

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.calls += 1
        return self.replies.pop(0)


async def test_structured_writer_falls_back_to_auto() -> None:
    forced, free = Forced(THINKING), Free(call("Question", {"question": "q"}))
    writer = StructuredWriter(forced, free, Question, ("u", "kimi"))
    assert (await writer.ainvoke([]))["parsed"].question == "q" and forced.calls == 1


def test_parse_free() -> None:
    assert parse_free(call("Question", {"question": "q"}), Question)["parsed"].question == "q"
    text = AIMessage(content='{"question": "w"}')
    assert parse_free(text, Question)["parsed"].question == "w"
    plain = parse_free(AIMessage(content="q?"), Question)
    assert plain["parsed"] is None and "без вызова Question" in plain["parsing_error"]


def test_structured_for_openai_compatible() -> None:
    model = ChatOpenAI(model="kimi-k2.7-code", api_key="k", base_url="https://api.moonshot.ai/v1")  # type: ignore[arg-type]
    writer = create_structured_writer(model, Question)
    assert isinstance(writer, StructuredWriter)
    assert writer.key == ("https://api.moonshot.ai/v1", "kimi-k2.7-code")
