"""Spec 025 §6: models from a preset, structured output of thinking models — no network."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from vacancy_aggregator.analyst import models
from vacancy_aggregator.analyst.graph import SqlDraft
from vacancy_aggregator.analyst.models import (
    StructuredWriter,
    parse_free,
    refuses_forced_tool,
    structured,
)


class Refused(Exception):
    status_code = 400


THINKING = Refused(
    "Error code: 400 - {'error': {'message': \"tool_choice 'specified' is incompatible with"
    ' thinking enabled"}}'
)


class Forced:
    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.calls = error, 0

    async def ainvoke(self, messages: Any) -> Any:
        self.calls += 1
        if self.error:
            raise self.error
        return {"raw": AIMessage(content=""), "parsed": SqlDraft(reasoning="f", sql="select 1")}


class Free:
    def __init__(self, *replies: AIMessage) -> None:
        self.replies, self.calls = list(replies), 0

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.calls += 1
        return self.replies.pop(0)


def call(args: dict[str, Any]) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": "SqlDraft", "args": args, "id": "1"}])


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "_AUTO_TOOL_CHOICE", set())


async def test_thinking_model_falls_back_to_auto_and_remembers() -> None:
    forced = Forced(THINKING)
    free = Free(
        call({"reasoning": "r", "sql": "select 2"}), call({"reasoning": "r", "sql": "select 3"})
    )
    writer = StructuredWriter(forced, free, SqlDraft, ("https://api.moonshot.ai/v1", "kimi"))
    out = await writer.ainvoke([])
    assert out["parsed"].sql == "select 2" and forced.calls == 1
    # another run with the same model: straight to auto
    other = StructuredWriter(forced, free, SqlDraft, ("https://api.moonshot.ai/v1", "kimi"))
    assert (await other.ainvoke([]))["parsed"].sql == "select 3"
    assert forced.calls == 1 and free.calls == 2


async def test_forced_works_and_other_errors_are_raised() -> None:
    forced, free = Forced(), Free()
    writer = StructuredWriter(forced, free, SqlDraft, ("u", "m"))
    assert (await writer.ainvoke([]))["parsed"].sql == "select 1" and free.calls == 0
    for error in (Refused("Error code: 400 - max_tokens too large"), PermissionError("401")):
        with pytest.raises(type(error)):
            await StructuredWriter(Forced(error), free, SqlDraft, ("u", "m")).ainvoke([])
    assert not refuses_forced_tool(PermissionError("tool_choice"))  # not a 400


def test_parse_free() -> None:
    assert (
        parse_free(call({"reasoning": "r", "sql": "select 1"}), SqlDraft)["parsed"].sql
        == "select 1"
    )
    text = AIMessage(content='Вот:\n```json\n{"reasoning": "r", "sql": "select 4"}\n```')
    assert parse_free(text, SqlDraft)["parsed"].sql == "select 4"
    plain = parse_free(AIMessage(content="SELECT 1"), SqlDraft)
    assert plain["parsed"] is None and "без вызова SqlDraft" in plain["parsing_error"]
    broken = parse_free(call({"sql": "select 1"}), SqlDraft)  # no reasoning
    assert broken["parsed"] is None and "reasoning" in broken["parsing_error"]


def test_structured_for_openai_compatible() -> None:
    model = ChatOpenAI(model="kimi-k2.7-code", api_key="k", base_url="https://api.moonshot.ai/v1")  # type: ignore[arg-type]
    writer = structured(model, SqlDraft)
    assert isinstance(writer, StructuredWriter)
    assert writer.key == ("https://api.moonshot.ai/v1", "kimi-k2.7-code")
