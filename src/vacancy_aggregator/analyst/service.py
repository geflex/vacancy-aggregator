"""A run of the analyst, shared by the API and the CLI (spec 025 §7).

The graph runs in its own task and sends what happens into a queue; the caller reads events from
it. Stopping (the stop request or the client going away) cancels the task; the run is saved
`stopped` with what it had. Every outcome lands in `analyst_runs` (§8).
"""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

import asyncpg
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.analyst import runs
from vacancy_aggregator.analyst.graph import (
    GRAPH,
    Attempt,
    Deps,
    LookupRecord,
    State,
    Update,
    add_tokens,
    recursion_limit,
)
from vacancy_aggregator.analyst.lookup import Found, Registries, lookup
from vacancy_aggregator.analyst.match import match_settings
from vacancy_aggregator.analyst.models import ToolWriter, create_chat_model
from vacancy_aggregator.analyst.places import places_settings
from vacancy_aggregator.analyst.role import ROLE, analyst_dsn
from vacancy_aggregator.analyst.sandbox import Result, Sandbox
from vacancy_aggregator.analyst.schema import describe
from vacancy_aggregator.config.env import EnvSettings
from vacancy_aggregator.config.models import AnalystSettings, parse_duration
from vacancy_aggregator.cv.match import Experience
from vacancy_aggregator.domain.cv import ranking_experience
from vacancy_aggregator.llm.config import (
    ANALYST_STEPS,
    ChatCommand,
    LlmConfig,
    LLMRequest,
    Provider,
)
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.places.store import current_places
from vacancy_aggregator.prompts import PromptMissing, get_library
from vacancy_aggregator.skills.registry import Registry
from vacancy_aggregator.specializations.store import current_specializations

CONNECT_TIMEOUT = 10.0

# Runs in progress by id: the stop request cancels the task (spec 025 §7.3).
_running: dict[int, asyncio.Task[None]] = {}
# Saves of finished runs survive the request's cancellation.
_pending: set[asyncio.Task[None]] = set()


class AnalystUnavailable(Exception):
    """The analyst cannot run: what to set up, for the UI."""


@dataclass(frozen=True)
class Prepared:
    command: ChatCommand
    provider: Provider
    api_key: str
    steps: dict[str, LLMRequest]
    prompts: dict[str, str]
    limits: AnalystSettings
    database_url: str
    db_password: str
    match_floor: float = 0.0  # the skill match's floor, as in the feed (spec 011 §6.2)


def prepare(
    config: LlmConfig,
    secrets: SecretStore,
    env: EnvSettings,
    limits: AnalystSettings,
    command_id: str | None,
    match_floor: float = 0.0,
) -> Prepared:
    if env.analyst_db_password is None:
        raise AnalystUnavailable(
            "Аналитик выключен: задайте VA_ANALYST_DB_PASSWORD в .env и перезапустите api"
            f" (va db upgrade даст этот пароль роли {ROLE})."
        )
    command = config.command(command_id) if command_id else config.default_command("analyst")
    if command is None:
        raise AnalystUnavailable(
            f"Нет команды аналитика {command_id!r}: добавьте её в «Настройки → LLM»."
            if command_id
            else "Нет команды аналитика: добавьте её в «Настройки → LLM»."
        )
    if command.kind != "analyst":
        raise AnalystUnavailable(f"Команда {command.id!r} не для аналитика.")
    if not command.enabled:
        raise AnalystUnavailable(f"Команда {command.id!r} выключена.")
    provider = config.provider(command.provider)
    if provider is None:
        raise AnalystUnavailable(f"Нет провайдера {command.provider!r}.")
    found = secrets.resolve(provider)
    if found is None:
        raise AnalystUnavailable(f"Не задан ключ API провайдера {provider.title}.")
    library = get_library()
    try:
        prompts = {
            step: library.text(
                config.step(command, step).prompt,
                f"builtin.analyst.{step}",
            )
            for step in ANALYST_STEPS
        }
    except PromptMissing as exc:
        raise AnalystUnavailable(str(exc)) from exc
    steps = {step: config.effective(command, step=step) for step in ANALYST_STEPS}
    return Prepared(
        command=command,
        provider=provider,
        api_key=found[0],
        steps=steps,
        prompts=prompts,
        limits=limits,
        database_url=env.database_url,
        db_password=env.analyst_db_password.get_secret_value(),
        match_floor=match_floor,
    )


def make_sandbox(prepared: Prepared) -> Sandbox:
    dsn = analyst_dsn(prepared.database_url, prepared.db_password)

    async def connect() -> asyncpg.Connection:
        return await asyncpg.connect(dsn, timeout=CONNECT_TIMEOUT)

    return Sandbox(
        connect,
        timeout=parse_duration(prepared.limits.statement_timeout),
        row_limit=prepared.limits.row_limit,
    )


@dataclass
class _Track:
    """What the run has come to, from the graph's updates."""

    attempts: list[Attempt] = field(default_factory=list)
    lookups: list[LookupRecord] = field(default_factory=list)
    tokens: dict[str, dict[str, int]] = field(default_factory=dict)
    result: dict[str, Any] | None = None
    sql: str | None = None
    answer: str = ""
    status: str = "running"
    reason: str | None = None

    def apply(self, update: Update) -> list[dict[str, Any]]:
        """Fold one node's update in; the events to send."""
        events: list[dict[str, Any]] = []
        for attempt in update.get("attempts", []):
            self.attempts.append(attempt)
            events.append({"attempt": attempt})
        for found in update.get("lookups", []):
            self.lookups.append(found)
            events.append({"lookup": found})
        if "tokens" in update:
            self.tokens = add_tokens(self.tokens, update["tokens"])
        for key in ("result", "sql", "answer", "status", "reason"):
            if key in update:
                setattr(self, key, update[key])
        return events

    def totals(self) -> tuple[int, int]:
        return (
            sum(t["input"] for t in self.tokens.values()),
            sum(t["output"] for t in self.tokens.values()),
        )


async def run_stream(
    factory: async_sessionmaker[AsyncSession],
    prepared: Prepared,
    question: str,
    registry: Registry,
    *,
    sandbox: Sandbox | None = None,
    deps_override: Callable[[Deps], Deps] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Events: `{run_id}`, `{step}`…, `{lookup}`… and `{attempt}`…, then `{result, sql, answer}` or
    `{no_answer}`, and `{done, status, tokens, duration_ms}`; or `{error}`."""
    command = prepared.command
    prompts = prepared.prompts
    async with factory.begin() as session:
        row = await runs.start(
            session,
            question=question,
            command_id=command.id,
            provider_id=prepared.provider.id,
            model=prepared.steps["generate_sql"].model,
            params=prepared.steps["generate_sql"].params,
            prompts=prompts,
        )
        run_id = row.id
    yield {"run_id": run_id}

    box = sandbox or make_sandbox(prepared)
    mine: Experience | None = None

    async def experience() -> Experience:
        nonlocal mine
        if mine is None:
            async with factory() as s:
                mine = await ranking_experience(s, registry)
        return mine

    registries = Registries(
        skills=registry, places=current_places(), specializations=current_specializations()
    )

    async def run_sql(sql: str, views: frozenset[str]) -> Result:
        settings = places_settings(registries.places, views)
        if views - {"places"}:
            async with factory() as s:
                settings |= await match_settings(
                    s, registry, views, await experience(), prepared.match_floor
                )
        return await box.run(sql, settings)

    async def find(dictionary: str, query: str) -> Found:
        return await lookup(box, registries, dictionary, query, prepared.limits.lookup_rows)

    async def schema() -> str:
        return await describe(box, profile_filled=bool(await experience()))

    sql = prepared.steps["generate_sql"]
    answer = prepared.steps["answer"]
    sql_model = create_chat_model(prepared.provider, prepared.api_key, sql.model, sql.params)
    answer_model = create_chat_model(
        prepared.provider, prepared.api_key, answer.model, answer.params
    )
    deps = Deps(
        sql_writer=ToolWriter(sql_model),
        answerer=answer_model,
        run_sql=run_sql,
        lookup=find,
        describe=schema,
        limits=prepared.limits,
        prompts=prompts,
    )
    if deps_override is not None:
        deps = deps_override(deps)

    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    initial: State = {
        "question": question,
        "dialog": [],
        "attempts": [],
        "lookups": [],
        "tokens": {},
    }

    async def work() -> None:
        try:
            async for mode, chunk in GRAPH.astream(
                initial,
                context=deps,
                config={"recursion_limit": recursion_limit(prepared.limits)},
                stream_mode=["custom", "updates"],
            ):
                await queue.put((mode, chunk))
            await queue.put(("end", None))
        except asyncio.CancelledError:
            await queue.put(("stopped", None))
            raise
        except Exception as exc:  # the provider, the role, the database: the run fails
            await queue.put(("error", exc))

    task = asyncio.create_task(work())
    _running[run_id] = task
    track = _Track()
    error: str | None = None
    started = time.monotonic()
    try:
        while True:
            mode, chunk = await queue.get()
            if mode == "custom":
                yield chunk
            elif mode == "updates":
                for update in chunk.values():  # node → its Update, None if it returned none
                    for event in track.apply(update or Update()):
                        yield event
            elif mode == "error":
                track.status, error = "error", _error_text(chunk)
                yield {"error": error}
                break
            elif mode == "stopped":
                track.status = "stopped"
                break
            else:
                break
        if track.status == "done":
            yield {"result": track.result, "sql": track.sql, "answer": track.answer}
        elif track.status == "no_answer":
            yield {"no_answer": track.reason, "result": track.result, "sql": track.sql}
        inp, out = track.totals()
        yield {
            "done": True,
            "status": track.status,
            "tokens": {"input": inp, "output": out, "steps": track.tokens},
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
    finally:
        _running.pop(run_id, None)
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if track.status == "running":  # the client went away
            track.status = "stopped"
        inp, out = track.totals()
        values = {
            "attempts": track.attempts,
            "lookups": track.lookups,
            "sql": track.sql,
            "answer": track.answer if track.status == "done" else (track.reason or ""),
            "result": track.result,
            "status": track.status,
            "error": error,
            "tokens": track.tokens,
            "input_tokens": inp,
            "output_tokens": out,
            "duration_ms": round((time.monotonic() - started) * 1000),
        }

        async def save() -> None:
            async with factory.begin() as session:
                await runs.finish(session, run_id, **values)

        saving = asyncio.create_task(save())
        _pending.add(saving)
        saving.add_done_callback(_pending.discard)
        await asyncio.shield(saving)


def stop(run_id: int) -> bool:
    task = _running.get(run_id)
    if task is None:
        return False
    task.cancel()
    return True


def _error_text(exc: BaseException) -> str:
    if isinstance(
        exc, asyncpg.InvalidPasswordError | asyncpg.InvalidAuthorizationSpecificationError
    ):
        return (
            f"Роль {ROLE} не пускает в базу: пароль в VA_ANALYST_DB_PASSWORD и у роли расходятся"
            " — перезапустите api (va db upgrade задаст пароль)."
        )
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__
