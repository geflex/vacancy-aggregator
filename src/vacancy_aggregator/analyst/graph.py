"""The analyst's graph (spec 025 §4): a state machine, the LLM works inside the steps.

    schema → generate_sql → validate ─┬─ ok ──→ execute ─┬─ rows ─────────→ answer → END
                  ↑                   │                  ├─ 0 rows, once ─┐
                  ├── error, attempts left ──────────────┤                │
                  └──────────────────────────────────────┼────────────────┘
                                      └── no attempts / tokens left ─→ give_up → END

The order is fixed by the edges; the model chooses no tools. Errors of the query come back to the
model as feedback, not as exceptions. The dependencies of a run — models, sandbox, match data —
come in the runtime context, so one compiled graph serves every run.
"""

import operator
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, NotRequired, Protocol, TypedDict

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import RetryPolicy
from pydantic import BaseModel, Field

from vacancy_aggregator.analyst.sandbox import ExecutionError, Result
from vacancy_aggregator.analyst.validate import Checked, SqlError, validate
from vacancy_aggregator.config.models import AnalystSettings
from vacancy_aggregator.llm.config import ANALYST_STEPS

PROMPTS_DIR = Path(__file__).parent / "prompts"
DEFAULT_PROMPTS = {
    step: (PROMPTS_DIR / f"{step}.txt").read_text(encoding="utf-8") for step in ANALYST_STEPS
}
CELL_CHARS = 300  # a long text in the answer's prompt is cut


class SqlDraft(BaseModel):
    """The query for the question, or why there is none."""

    reasoning: str = Field(description="Одно-два предложения: какие таблицы и фильтры и почему.")
    sql: str | None = Field(None, description="Один запрос SELECT к схеме analyst.")
    cannot_answer: str | None = Field(
        None, description="Почему по этим данным ответить нельзя; тогда sql не нужен."
    )


class Draft(TypedDict):
    """`SqlDraft` in the state; `invalid` — the model did not fill the schema (the parse error)."""

    reasoning: str
    sql: str | None
    cannot_answer: str | None
    invalid: NotRequired[str]


class Attempt(TypedDict):
    n: int
    sql: str | None
    reasoning: str
    error: str | None
    rows: int | None
    empty: bool


def add_tokens(
    a: dict[str, dict[str, int]], b: dict[str, dict[str, int]]
) -> dict[str, dict[str, int]]:
    """Tokens by step, summed over the step's calls."""
    out = {step: dict(v) for step, v in a.items()}
    for step, usage in b.items():
        current = out.setdefault(step, {"input": 0, "output": 0})
        for k in ("input", "output"):
            current[k] += usage.get(k, 0)
    return out


class State(TypedDict):
    question: str
    schema: NotRequired[str]
    draft: NotRequired[Draft]
    attempts: Annotated[list[Attempt], operator.add]
    result: NotRequired[dict[str, Any] | None]
    sql: NotRequired[str | None]
    answer: NotRequired[str]
    checked: NotRequired[Checked | None]  # the last draft's query if it passed the check
    status: NotRequired[Literal["done", "no_answer"]]
    reason: NotRequired[str | None]
    tokens: Annotated[dict[str, dict[str, int]], add_tokens]


class Update(TypedDict, total=False):
    """What a node returns: some fields of `State`; `attempts` and `tokens` go to the reducers.
    Keep in step with `State`."""

    schema: str
    draft: Draft
    attempts: list[Attempt]
    result: dict[str, Any] | None
    sql: str | None
    answer: str
    checked: Checked | None
    status: Literal["done", "no_answer"]
    reason: str | None
    tokens: dict[str, dict[str, int]]


class SqlWriter(Protocol):
    """Structured output: messages → `{raw, parsed: SqlDraft | None, parsing_error}`."""

    async def ainvoke(self, messages: Any, /) -> Any: ...


@dataclass
class Deps:
    """What a run needs (the runtime context of the graph)."""

    sql_writer: SqlWriter
    answerer: BaseChatModel
    run_sql: Callable[[str, frozenset[str]], Awaitable[Result]]  # sql, match views it reads
    describe: Callable[[], Awaitable[str]]
    limits: AnalystSettings
    prompts: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_PROMPTS))


def _transient(exc: BaseException) -> bool:
    """Worth retrying: rate limits, server errors, the network (spec 025 §4)."""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status in (408, 409, 429) or status >= 500
    if isinstance(exc, httpx.TransportError | TimeoutError | ConnectionError):
        return True
    return type(exc).__name__ in {"APIConnectionError", "APITimeoutError"}


RETRY = RetryPolicy(max_attempts=3, initial_interval=2.0, retry_on=_transient)


def _usage(message: Any) -> dict[str, int]:
    usage = getattr(message, "usage_metadata", None) or {}
    return {"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0)}


def _spent(state: State) -> int:
    return sum(u["input"] + u["output"] for u in state.get("tokens", {}).values())


def _feedback(attempts: list[Attempt]) -> str:
    lines = []
    for a in attempts:
        lines.append(f"### Попытка {a['n']}\n```sql\n{a['sql'] or ''}\n```")
        if a["error"]:
            lines.append(f"Ошибка: {a['error']}")
        elif a["empty"]:
            lines.append("Результат пуст (0 строк): проверь значения и регистр в фильтрах.")
    return "\n".join(lines)


# --- nodes ---------------------------------------------------------------------------------------


async def schema_node(state: State, runtime: Runtime[Deps]) -> Update:
    get_stream_writer()({"step": "schema"})
    return {"schema": await runtime.context.describe()}


async def generate_sql(state: State, runtime: Runtime[Deps]) -> Update:
    deps = runtime.context
    get_stream_writer()({"step": "generate_sql", "n": len(state["attempts"]) + 1})
    user = f"## Вопрос\n\n{state['question']}"
    if state["attempts"]:
        user += f"\n\n## Прошлые попытки\n\n{_feedback(state['attempts'])}"
    messages = [
        SystemMessage(f"{deps.prompts['generate_sql'].strip()}\n\n{state['schema']}"),
        HumanMessage(user),
    ]
    out = await deps.sql_writer.ainvoke(messages)
    tokens = {"generate_sql": _usage(out.get("raw"))}
    parsed: SqlDraft | None = out.get("parsed")
    if parsed is None:  # the model did not fill the schema: an attempt with an error
        error = out.get("parsing_error")
        invalid: Draft = {
            "reasoning": "",
            "sql": None,
            "cannot_answer": None,
            "invalid": str(error or ""),
        }
        return {"draft": invalid, "tokens": tokens}
    draft: Draft = {
        "reasoning": parsed.reasoning,
        "sql": parsed.sql,
        "cannot_answer": parsed.cannot_answer,
    }
    return {"draft": draft, "tokens": tokens}


def _attempt(
    state: State,
    *,
    sql: str | None = None,
    error: str | None = None,
    rows: int | None = None,
    empty: bool = False,
) -> Attempt:
    """The attempt at the last draft; `sql` — the checked query instead of the draft's."""
    draft = state.get("draft")
    return {
        "n": len(state["attempts"]) + 1,
        "sql": sql if sql is not None else (draft["sql"] if draft else None),
        "reasoning": draft["reasoning"] if draft else "",
        "error": error,
        "rows": rows,
        "empty": empty,
    }


async def validate_node(state: State, runtime: Runtime[Deps]) -> Update:
    draft = state.get("draft")
    invalid = draft.get("invalid") if draft else None
    sql = draft["sql"] if draft else None
    if invalid is not None:
        error = "ответ модели не по схеме SqlDraft" + (f": {invalid}" if invalid else "")
    elif not sql:
        error = "в ответе модели нет запроса"
    else:
        try:
            return {"checked": validate(sql)}
        except SqlError as exc:
            error = str(exc)
    return {"attempts": [_attempt(state, error=error)], "checked": None}


async def execute(state: State, runtime: Runtime[Deps]) -> Update:
    get_stream_writer()({"step": "execute"})
    checked = state.get("checked")
    if checked is None:  # the edges lead here only after a passed check
        raise RuntimeError("execute without a checked query")
    try:
        result = await runtime.context.run_sql(checked.sql, checked.match_views)
    except ExecutionError as exc:
        return {"attempts": [_attempt(state, sql=checked.sql, error=str(exc))]}
    attempt = _attempt(state, sql=checked.sql, rows=len(result.rows), empty=not result.rows)
    return {"attempts": [attempt], "result": result.as_dict(), "sql": checked.sql}


def _table(result: dict[str, Any], limit: int) -> str:
    def cell(value: Any) -> str:
        text = "" if value is None else str(value)
        text = " ".join(text.split())
        return text if len(text) <= CELL_CHARS else text[:CELL_CHARS] + "…"

    rows = result["rows"][:limit]
    lines = [" | ".join(result["columns"])] + [" | ".join(cell(v) for v in r) for r in rows]
    shown = len(rows)
    total = len(result["rows"])
    if shown < total or result.get("truncated"):
        lines.append(f"(показано {shown} строк из {total}{'+' if result.get('truncated') else ''})")
    return "\n".join(lines)


async def answer(state: State, runtime: Runtime[Deps]) -> Update:
    deps = runtime.context
    get_stream_writer()({"step": "answer"})
    result = state.get("result") or {"columns": [], "rows": [], "truncated": False}
    table = _table(result, deps.limits.answer_rows) if result["rows"] else "0 строк"
    user = (
        f"## Вопрос\n\n{state['question']}\n\n## SQL\n\n```sql\n{state.get('sql')}\n```\n\n"
        f"## Результат\n\n{table}"
    )
    message = await deps.answerer.ainvoke(
        [SystemMessage(deps.prompts["answer"].strip()), HumanMessage(user)]
    )
    text = message.text if isinstance(message, AIMessage) else str(message.content)
    return {"answer": text.strip(), "status": "done", "tokens": {"answer": _usage(message)}}


async def give_up(state: State, runtime: Runtime[Deps]) -> Update:
    draft = state.get("draft")
    if draft and (reason := draft["cannot_answer"]):
        text = f"По этим данным ответить нельзя: {reason}"
    elif _spent(state) >= runtime.context.limits.max_run_tokens:
        text = "Исчерпан бюджет токенов на запуск."
    else:
        last = next((a["error"] for a in reversed(state["attempts"]) if a["error"]), None)
        text = f"Не удалось написать работающий запрос за {len(state['attempts'])} попыток."
        if last:
            text += f" Последняя ошибка: {last}"
    return {"status": "no_answer", "reason": text}


# --- edges ---------------------------------------------------------------------------------------


def _can_retry(state: State, limits: AnalystSettings) -> bool:
    return len(state["attempts"]) < limits.max_attempts and _spent(state) < limits.max_run_tokens


def after_generate(state: State, runtime: Runtime[Deps]) -> str:
    draft = state.get("draft")
    if draft and draft["cannot_answer"] and not draft["sql"]:
        return "give_up"
    return "validate"


def after_validate(state: State, runtime: Runtime[Deps]) -> str:
    if state.get("checked") is not None:
        return "execute"
    return "generate_sql" if _can_retry(state, runtime.context.limits) else "give_up"


def after_execute(state: State, runtime: Runtime[Deps]) -> str:
    limits = runtime.context.limits
    last = state["attempts"][-1]
    if last["error"]:
        return "generate_sql" if _can_retry(state, limits) else "give_up"
    if _spent(state) >= limits.max_run_tokens:
        return "give_up"  # the result stays in the state: a partial answer
    if (
        last["empty"]
        and sum(a["empty"] for a in state["attempts"]) == 1
        and _can_retry(state, limits)
    ):
        return "generate_sql"  # one more try with «the result is empty» (spec 025 §4)
    return "answer"


def build(retry: RetryPolicy = RETRY) -> CompiledStateGraph[State, Deps, Any, Any]:
    g = StateGraph(State, context_schema=Deps)
    g.add_node("schema", schema_node)
    g.add_node("generate_sql", generate_sql, retry_policy=retry)
    g.add_node("validate", validate_node)
    g.add_node("execute", execute)
    g.add_node("answer", answer, retry_policy=retry)
    g.add_node("give_up", give_up)
    g.add_edge(START, "schema")
    g.add_edge("schema", "generate_sql")
    g.add_conditional_edges("generate_sql", after_generate, ["validate", "give_up"])
    g.add_conditional_edges("validate", after_validate, ["execute", "generate_sql", "give_up"])
    g.add_conditional_edges("execute", after_execute, ["answer", "generate_sql", "give_up"])
    g.add_edge("answer", END)
    g.add_edge("give_up", END)
    return g.compile()


GRAPH = build()


def recursion_limit(limits: AnalystSettings) -> int:
    """An emergency stop only: the attempts and the token budget end a run first."""
    return 4 * limits.max_attempts + 10
