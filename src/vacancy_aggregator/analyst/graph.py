"""The analyst's graph (spec 025 §4): a state machine, the LLM works inside the steps.

    schema → generate_sql ─┬─ lookup ──→ lookup ─────────────────────────→ generate_sql
                           ├─ run_sql ─→ validate ─ ok → execute ─ rows ─→ answer → END
                           │                └── error; 0 rows once ──────→ generate_sql
                           │                    (attempts left)
                           └─ cannot_answer; no attempts / tokens left ──→ give_up → END

The model only chooses among the tools of `generate_sql` (§4.1); where to go next is the edges'.
The step is a dialog by the tool protocol: every call of the model gets a reply — the lookup's
values, the query's error — and the next call sees them. Errors come back to the model as
feedback, not as exceptions. The dependencies of a run — models, sandbox, match data — come in the
runtime context, so one compiled graph serves every run.
"""

import operator
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, NotRequired, Protocol, TypedDict

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import RetryPolicy

from vacancy_aggregator.analyst.lookup import Found, describe_found
from vacancy_aggregator.analyst.sandbox import ExecutionError, Result
from vacancy_aggregator.analyst.tools import (
    Call,
    CannotAnswer,
    Lookup,
    RunSql,
    parse_calls,
    tool_specs,
)
from vacancy_aggregator.analyst.validate import Checked, SqlError, validate
from vacancy_aggregator.config.models import AnalystSettings
from vacancy_aggregator.llm.config import ANALYST_STEPS

PROMPTS_DIR = Path(__file__).parent / "prompts"
DEFAULT_PROMPTS = {
    step: (PROMPTS_DIR / f"{step}.txt").read_text(encoding="utf-8") for step in ANALYST_STEPS
}
CELL_CHARS = 300  # a long text in the answer's prompt is cut
EMPTY_RESULT = (
    "Результат пуст (0 строк): проверь значения и регистр в фильтрах; написание значений можно"
    " найти через lookup."
)

Route = Literal["validate", "lookup", "give_up", "retry"]


class Draft(TypedDict):
    """The model's decision in the state; `invalid` — no usable call (why), `call_id` — the call
    to reply to (None: arguments came as text)."""

    reasoning: str
    sql: str | None
    cannot_answer: str | None
    call_id: str | None
    invalid: NotRequired[str]


class Attempt(TypedDict):
    n: int
    sql: str | None
    reasoning: str
    error: str | None
    rows: int | None
    empty: bool


class PendingLookup(TypedDict):
    id: str | None
    dictionary: str
    query: str


class LookupRecord(TypedDict):
    """A lookup in the run's journal (§8): `before_attempt` — the attempt it came before."""

    n: int
    before_attempt: int
    dictionary: str
    query: str
    total: int | None
    columns: list[str]
    rows: list[list[Any]]
    error: str | None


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
    # The dialog of `generate_sql` after the system prompt and the question.
    dialog: Annotated[list[BaseMessage], operator.add]
    route: NotRequired[Route]
    draft: NotRequired[Draft]
    pending: NotRequired[list[PendingLookup]]
    attempts: Annotated[list[Attempt], operator.add]
    lookups: Annotated[list[LookupRecord], operator.add]
    result: NotRequired[dict[str, Any] | None]
    sql: NotRequired[str | None]
    answer: NotRequired[str]
    checked: NotRequired[Checked | None]  # the last draft's query if it passed the check
    status: NotRequired[Literal["done", "no_answer"]]
    reason: NotRequired[str | None]
    tokens: Annotated[dict[str, dict[str, int]], add_tokens]


class Update(TypedDict, total=False):
    """What a node returns: some fields of `State`; `dialog`, `attempts`, `lookups` and
    `tokens` go to the reducers. Keep in step with `State`."""

    schema: str
    dialog: list[BaseMessage]
    route: Route
    draft: Draft
    pending: list[PendingLookup]
    attempts: list[Attempt]
    lookups: list[LookupRecord]
    result: dict[str, Any] | None
    sql: str | None
    answer: str
    checked: Checked | None
    status: Literal["done", "no_answer"]
    reason: str | None
    tokens: dict[str, dict[str, int]]


class SqlWriter(Protocol):
    """The model of `generate_sql`: messages and the offered tools → the model's message."""

    async def ainvoke(self, messages: Any, tools: list[dict[str, Any]], /) -> Any: ...


@dataclass
class Deps:
    """What a run needs (the runtime context of the graph)."""

    sql_writer: SqlWriter
    answerer: BaseChatModel
    run_sql: Callable[[str, frozenset[str]], Awaitable[Result]]  # sql, virtual views it reads
    lookup: Callable[[str, str], Awaitable[Found]]  # dictionary, query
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


def _reply(call_id: str | None, text: str) -> BaseMessage:
    """The reply to a call; to arguments given as text — a plain message."""
    return ToolMessage(text, tool_call_id=call_id) if call_id else HumanMessage(text)


def _lookups_left(state: State, limits: AnalystSettings) -> int:
    return max(0, limits.max_lookups - len(state.get("lookups", [])))


# --- nodes ---------------------------------------------------------------------------------------


async def schema_node(state: State, runtime: Runtime[Deps]) -> Update:
    get_stream_writer()({"step": "schema"})
    return {"schema": await runtime.context.describe()}


async def generate_sql(state: State, runtime: Runtime[Deps]) -> Update:
    deps = runtime.context
    get_stream_writer()({"step": "generate_sql", "n": len(state["attempts"]) + 1})
    left = _lookups_left(state, deps.limits)
    offered = ["run_sql", "lookup", "cannot_answer"] if left else ["run_sql", "cannot_answer"]
    messages = [
        SystemMessage(f"{deps.prompts['generate_sql'].strip()}\n\n{state['schema']}"),
        HumanMessage(f"## Вопрос\n\n{state['question']}"),
        *state.get("dialog", []),
    ]
    message = await deps.sql_writer.ainvoke(messages, tool_specs(offered))
    update = decide(state, message, parse_calls(message, offered), left)
    update["tokens"] = {"generate_sql": _usage(message)}
    return update


def decide(state: State, message: Any, calls: list[Call], lookups_left: int) -> Update:
    """What the model's turn comes to (§4.1): one `run_sql` or `cannot_answer`, or lookups.
    Every call that is not carried out gets its reply here."""
    dialog: list[BaseMessage] = [message]
    sql = [c for c in calls if c.name == "run_sql"]
    cannot = [c for c in calls if c.name == "cannot_answer"]
    looks = [c for c in calls if c.name == "lookup"]
    other = [c for c in calls if c.name not in ("run_sql", "cannot_answer", "lookup")]

    def skip(skipped: list[Call], why: str) -> None:
        dialog.extend(_reply(c.id, why) for c in skipped)

    dialog.extend(_reply(c.id, c.error or "неизвестный инструмент") for c in other)

    if sql:
        first = sql[0]
        skip(sql[1:], "не выполнено: в одном ходе — один run_sql")
        skip(looks + cannot, "не выполнено: в этом ходе уже есть run_sql")
        draft: Draft = {"reasoning": "", "sql": None, "cannot_answer": None, "call_id": first.id}
        if first.error:
            draft["invalid"] = first.error
        elif isinstance(first.args, RunSql):
            draft["reasoning"], draft["sql"] = first.args.reasoning, first.args.sql
        return {"dialog": dialog, "draft": draft, "route": "validate"}

    if cannot:
        reason = cannot[0].args.reason if isinstance(cannot[0].args, CannotAnswer) else ""
        draft = {
            "reasoning": "",
            "sql": None,
            "cannot_answer": reason or "модель не объяснила почему",
            "call_id": cannot[0].id,
        }
        return {"dialog": dialog, "draft": draft, "route": "give_up"}

    pending: list[PendingLookup] = []
    for c in looks:
        if c.error:
            skip([c], c.error)
        elif len(pending) >= lookups_left:
            skip([c], "не выполнено: лимит поисков на запуск исчерпан — пиши запрос")
        elif isinstance(c.args, Lookup):
            pending.append({"id": c.id, "dictionary": c.args.dictionary, "query": c.args.query})
    if pending:
        return {"dialog": dialog, "pending": pending, "route": "lookup"}

    # Nothing to carry out: an attempt with an error.
    errors = [c.error for c in calls if c.error]
    error = errors[0] if errors else "ответ без вызова инструмента (run_sql, lookup, cannot_answer)"
    if not calls:
        dialog.append(HumanMessage(f"Ошибка: {error}. Ответь вызовом инструмента."))
    attempt: Attempt = {
        "n": len(state["attempts"]) + 1,
        "sql": None,
        "reasoning": "",
        "error": error,
        "rows": None,
        "empty": False,
    }
    return {"dialog": dialog, "attempts": [attempt], "route": "retry"}


async def lookup_node(state: State, runtime: Runtime[Deps]) -> Update:
    deps = runtime.context
    get_stream_writer()({"step": "lookup"})
    done = len(state.get("lookups", []))
    records: list[LookupRecord] = []
    dialog: list[BaseMessage] = []
    for i, p in enumerate(state.get("pending", [])):
        record: LookupRecord = {
            "n": done + i + 1,
            "before_attempt": len(state["attempts"]) + 1,
            "dictionary": p["dictionary"],
            "query": p["query"],
            "total": None,
            "columns": [],
            "rows": [],
            "error": None,
        }
        try:
            found = await deps.lookup(p["dictionary"], p["query"])
        except ExecutionError as exc:
            record["error"] = str(exc)
            text = f"Ошибка поиска: {exc}"
        else:
            record["total"], record["columns"], record["rows"] = (
                found.total,
                found.columns,
                found.rows,
            )
            text = describe_found(p["dictionary"], p["query"], found)
        records.append(record)
        dialog.append(_reply(p["id"], text))
    return {"lookups": records, "dialog": dialog, "pending": []}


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


def _call_id(state: State) -> str | None:
    draft = state.get("draft")
    return draft["call_id"] if draft else None


async def validate_node(state: State, runtime: Runtime[Deps]) -> Update:
    draft = state.get("draft")
    invalid = draft.get("invalid") if draft else None
    sql = draft["sql"] if draft else None
    if invalid is not None:
        error = invalid
    elif not sql:
        error = "в вызове run_sql нет запроса"
    else:
        try:
            return {"checked": validate(sql)}
        except SqlError as exc:
            error = str(exc)
    return {
        "attempts": [_attempt(state, error=error)],
        "checked": None,
        "dialog": [_reply(_call_id(state), f"Запрос отклонён проверкой: {error}")],
    }


async def execute(state: State, runtime: Runtime[Deps]) -> Update:
    get_stream_writer()({"step": "execute"})
    checked = state.get("checked")
    if checked is None:  # the edges lead here only after a passed check
        raise RuntimeError("execute without a checked query")
    try:
        result = await runtime.context.run_sql(checked.sql, checked.virtual_views)
    except ExecutionError as exc:
        return {
            "attempts": [_attempt(state, sql=checked.sql, error=str(exc))],
            "dialog": [_reply(_call_id(state), f"Ошибка выполнения: {exc}")],
        }
    attempt = _attempt(state, sql=checked.sql, rows=len(result.rows), empty=not result.rows)
    update: Update = {"attempts": [attempt], "result": result.as_dict(), "sql": checked.sql}
    if not result.rows:
        update["dialog"] = [_reply(_call_id(state), EMPTY_RESULT)]
    return update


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
    if state.get("route") == "give_up" and draft and (reason := draft["cannot_answer"]):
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
    route = state.get("route", "validate")
    if route == "retry":
        return "generate_sql" if _can_retry(state, runtime.context.limits) else "give_up"
    if route == "lookup" and _spent(state) >= runtime.context.limits.max_run_tokens:
        return "give_up"
    return route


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
    g.add_node("lookup", lookup_node)
    g.add_node("validate", validate_node)
    g.add_node("execute", execute)
    g.add_node("answer", answer, retry_policy=retry)
    g.add_node("give_up", give_up)
    g.add_edge(START, "schema")
    g.add_edge("schema", "generate_sql")
    g.add_conditional_edges(
        "generate_sql", after_generate, ["validate", "lookup", "generate_sql", "give_up"]
    )
    g.add_edge("lookup", "generate_sql")
    g.add_conditional_edges("validate", after_validate, ["execute", "generate_sql", "give_up"])
    g.add_conditional_edges("execute", after_execute, ["answer", "generate_sql", "give_up"])
    g.add_edge("answer", END)
    g.add_edge("give_up", END)
    return g.compile()


GRAPH = build()


def recursion_limit(limits: AnalystSettings) -> int:
    """An emergency stop only: the attempts, the lookups and the token budget end a run first."""
    return 4 * limits.max_attempts + 2 * limits.max_lookups + 10
