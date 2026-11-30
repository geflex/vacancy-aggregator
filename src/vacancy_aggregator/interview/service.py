"""Interview sessions for the API (spec 026 §6, §8.4).

A request runs the session's graph until the next question (the graph waits in `interrupt()`) or
the end; the graph's state stays in the checkpointer between requests. A provider error leaves the
session `active` where it was: «continue» repeats the failed step. One request at a time per
session (a lock in the process: the API runs in one).
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.analyst.models import create_chat_model, create_structured_writer
from vacancy_aggregator.config.models import InterviewSettings, parse_duration
from vacancy_aggregator.cv.match import REQUIRED
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.db.models import InterviewSession, Vacancy
from vacancy_aggregator.domain import llm_context
from vacancy_aggregator.domain.cv import get_profile, ranking_experience
from vacancy_aggregator.interview import checkpoint, store
from vacancy_aggregator.interview.graph import (
    RECURSION_LIMIT,
    AskedItem,
    Deps,
    Grade,
    Graded,
    PlanData,
    Question,
    Reference,
    Reply,
    State,
    Usage,
    Writer,
    add_usage,
    build,
)
from vacancy_aggregator.interview.profile import ProfileContext, experience_text
from vacancy_aggregator.interview.topics import (
    Planned,
    Topic,
    plan_review,
    plan_vacancy,
    vacancy_topics,
)
from vacancy_aggregator.llm.config import (
    INTERVIEW_STEPS,
    ChatCommand,
    LlmConfig,
    LLMRequest,
    Provider,
)
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.prompts import PromptMissing, get_library
from vacancy_aggregator.skills.registry import NOT_SKILL, Registry, key

type GraphState = Literal["new", "waiting", "pending", "finished"]
type Action = Literal["start", "answer", "dont_know", "finish", "continue"]
type Saver = Callable[[], AbstractAsyncContextManager[Any]]

_locks: dict[int, asyncio.Lock] = {}
# Saves of the tokens survive the request's cancellation.
_pending: set[asyncio.Task[None]] = set()


class InterviewUnavailable(Exception):
    """A session cannot run: what to set up, for the UI."""


class InterviewError(Exception):
    """A request the session's state does not allow."""


@dataclass(frozen=True)
class Prepared:
    command: ChatCommand
    provider: Provider
    api_key: str
    steps: dict[str, LLMRequest]
    prompts: dict[str, str]


def prepare(config: LlmConfig, secrets: SecretStore, command_id: str | None) -> Prepared:
    command = config.command(command_id) if command_id else config.default_command("interview")
    if command is None:
        raise InterviewUnavailable(
            f"Нет команды подготовки {command_id!r}: добавьте её в «Настройки → LLM»."
            if command_id
            else "Нет команды подготовки: добавьте её в «Настройки → LLM»."
        )
    if command.kind != "interview":
        raise InterviewUnavailable(f"Команда {command.id!r} не для подготовки.")
    if not command.enabled:
        raise InterviewUnavailable(f"Команда {command.id!r} выключена.")
    provider = config.provider(command.provider)
    if provider is None:
        raise InterviewUnavailable(f"Нет провайдера {command.provider!r}.")
    found = secrets.resolve(provider)
    if found is None:
        raise InterviewUnavailable(f"Не задан ключ API провайдера {provider.title}.")
    library = get_library()
    try:
        prompts = {
            step: library.text(
                config.step(command, step).prompt,
                f"builtin.interview.{step}",
            )
            for step in INTERVIEW_STEPS
        }
    except PromptMissing as exc:
        raise InterviewUnavailable(str(exc)) from exc
    steps = {step: config.effective(command, step=step) for step in INTERVIEW_STEPS}
    return Prepared(
        command=command,
        provider=provider,
        api_key=found[0],
        steps=steps,
        prompts=prompts,
    )


@dataclass(frozen=True)
class Writers:
    asker: Writer
    grader: Writer
    explainer: Writer


def writers(prepared: Prepared) -> Writers:
    models = {
        step: create_chat_model(
            prepared.provider,
            prepared.api_key,
            prepared.steps[step].model,
            prepared.steps[step].params,
        )
        for step in INTERVIEW_STEPS
    }
    return Writers(
        asker=create_structured_writer(models["ask"], Question),
        grader=create_structured_writer(models["grade"], Grade),
        explainer=create_structured_writer(models["dont_know"], Reference),
    )


# --- planning ------------------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _md_text(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v)
    return "" if value is None else str(value)


def vacancy_context(vacancy: Vacancy, topics: list[Topic], chars: int) -> str:
    """The vacancy for the question's prompt (§4.1): title, company, grade, specialization,
    skills and the description cut to `chars`."""
    md = vacancy.effective_metadata or {}
    lines = [f"Название: {vacancy.effective_title}"]
    for label, field in (
        ("Компания", "company"),
        ("Грейд", "seniority"),
        ("Специализация", "specialization"),
    ):
        if text := _md_text(md.get(field)):
            lines.append(f"{label}: {text}")
    required = [t.topic for t in topics if t.weight >= REQUIRED]
    optional = [t.topic for t in topics if t.weight < REQUIRED]
    if required:
        lines.append(f"Навыки: {', '.join(required)}")
    if optional:
        lines.append(f"Необязательные навыки: {', '.join(optional)}")
    description = (vacancy.effective_description or "").strip()
    if len(description) > chars:
        description = description[:chars].rstrip() + "…"
    if description:
        lines.append(f"Описание:\n{description}")
    return "\n".join(lines)


async def vacancy_plan(
    session: AsyncSession,
    vacancy: Vacancy,
    registry: Registry,
    chosen: list[str] | None = None,
) -> tuple[list[Topic], list[Planned]]:
    """The vacancy's topics and the session's plan; `chosen` — the topics the user kept and
    added (an added one weighs as required)."""
    topics = vacancy_topics((vacancy.effective_metadata or {}).get("skills"), registry)
    if chosen is not None:
        own = {key(t.topic): t for t in topics}
        picked: list[Topic] = []
        for name in chosen:
            canonical = registry.canonical(name)
            if canonical == NOT_SKILL:
                continue
            name = canonical or " ".join(name.split())
            if name and key(name) not in {key(t.topic) for t in picked}:
                picked.append(own.get(key(name), Topic(name, REQUIRED)))
        selected = picked
    else:
        selected = topics
    mine = await ranking_experience(session, registry)
    seniority = (vacancy.effective_metadata or {}).get("seniority")
    plan = plan_vacancy(
        selected,
        seniority if isinstance(seniority, str) else None,
        mine,
        await store.stats(session),
        _now(),
    )
    return topics, plan


async def create(
    factory: async_sessionmaker[AsyncSession],
    prepared: Prepared,
    registry: Registry,
    settings: InterviewSettings,
    *,
    vacancy_id: int | None,
    topics: list[str] | None = None,
    questions: int | None = None,
    mode: str | None = None,
    profile_context: ProfileContext | None = None,
    note: str | None = None,
) -> int:
    """A new session with its plan and the context of its prompts, fixed now (§4.1)."""
    context_mode: ProfileContext = profile_context or settings.profile_context
    async with factory.begin() as session:
        vacancy = None
        if vacancy_id is not None:
            vacancy = await session.get(Vacancy, vacancy_id)
            if vacancy is None:
                raise InterviewError("вакансия не найдена")
            vacancy_topics_, plan = await vacancy_plan(session, vacancy, registry, topics)
            per_topic = settings.max_per_topic
            count = questions or settings.questions
            vacancy_text: str | None = vacancy_context(
                vacancy, vacancy_topics_, settings.vacancy_chars
            )
        else:
            stats = list((await store.stats(session)).values())
            plan = plan_review(stats, _now())
            if topics is not None:
                keep = {key(t) for t in topics}
                plan = [p for p in plan if key(p.topic) in keep]
            per_topic = settings.review_per_topic
            count = questions or len(plan) * per_topic
            vacancy_text = None
        if not plan:
            raise InterviewError(
                "у вакансии нет навыков для вопросов" if vacancy else "повторять пока нечего"
            )
        names = [p.topic for p in plan]
        profile = Profile.model_validate((await get_profile(session)).document)
        today = date.today()
        experience = {
            name: text
            for name in names
            if (
                text := experience_text(
                    context_mode, name, profile, registry, today, settings.profile_chars
                )
            )
        }
        stored = await llm_context.get(session)
        row = await store.create(
            session,
            kind="vacancy" if vacancy else "review",
            vacancy_id=vacancy.id if vacancy else None,
            vacancy_title=vacancy.effective_title if vacancy else "",
            mode=mode or settings.mode,
            profile_context=context_mode,
            questions=count,
            topics=[p.as_dict() for p in plan],
            context={
                "vacancy": vacancy_text,
                "experience": experience,
                "history": await store.history(session, names),
                "per_topic": per_topic,
                # The user's wishes from the chat (spec 045 §7.4): data for the questions.
                "note": (note or "").strip() or None,
                # Fixed now (spec 053 §4.3): a later edit of the documents changes no session.
                "memory": stored.effective_memory(),
                "profile_extra": stored.effective_profile_extra("interview"),
            },
            command_id=prepared.command.id,
            provider_id=prepared.provider.id,
            model=prepared.steps["ask"].model,
            params=prepared.steps["ask"].params,
            prompts=prepared.prompts,
        )
        return row.id


# --- running -------------------------------------------------------------------------------------


def _config(session_id: int) -> RunnableConfig:
    return {
        "configurable": {"thread_id": checkpoint.thread_id(session_id)},
        "recursion_limit": RECURSION_LIMIT,
    }


def graph_state(snapshot: Any) -> GraphState:
    if any(t.interrupts for t in snapshot.tasks):
        return "waiting"
    if snapshot.next:
        return "pending"
    return "finished" if snapshot.values else "new"


def _deps(
    factory: async_sessionmaker[AsyncSession],
    session_id: int,
    settings: InterviewSettings,
    w: Writers,
    prompts: dict[str, str],
) -> Deps:
    async def plan() -> PlanData:
        async with factory() as s:
            row = await store.get(s, session_id)
        context = row.context or {}
        return PlanData(
            plan=[Planned.of(t) for t in row.topics],
            questions=row.questions,
            per_topic=int(context.get("per_topic") or settings.max_per_topic),
            vacancy=context.get("vacancy"),
            experience=context.get("experience") or {},
            note=context.get("note"),
            memory=context.get("memory"),
            profile_extra=context.get("profile_extra"),
            history=context.get("history") or {},
        )

    async def save_question(item: AskedItem, usage: Usage) -> None:
        async with factory.begin() as s:
            await store.save_question(s, session_id, item, usage)

    async def save_grade(graded: Graded) -> None:
        async with factory.begin() as s:
            await store.save_grade(s, session_id, graded)

    async def finish(status: str, reason: str | None) -> dict[str, Any]:
        async with factory.begin() as s:
            return await store.finish(s, session_id, status, reason, settings)

    return Deps(
        asker=w.asker,
        grader=w.grader,
        explainer=w.explainer,
        plan=plan,
        save_question=save_question,
        save_grade=save_grade,
        finish=finish,
        limits=settings,
        prompts=prompts,
    )


def _events(node: str, update: dict[str, Any] | Any) -> list[dict[str, Any]]:
    if node == "__interrupt__":
        return [{"waiting": getattr(i, "value", {}).get("n")} for i in update]
    if not isinstance(update, dict):
        return []
    if node == "ask" and update.get("asked"):
        return [{"question": update["asked"][-1]}]
    if node in ("grade", "dont_know") and "graded" in update:
        return [{"grade": update["graded"]}]
    if node == "finish":
        return [{"summary": update.get("summary"), "status": update.get("status")}]
    return []


async def run(
    factory: async_sessionmaker[AsyncSession],
    settings: InterviewSettings,
    session_id: int,
    action: Action,
    *,
    saver: Saver,
    make_writers: Callable[[InterviewSession], Writers],
    reply: Reply | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Events of one request: `{step}`…, `{question}`, `{grade}`, `{waiting}`, `{summary}`,
    then `{done, state, status}`; or `{error}` (the session stays where it was)."""
    lock = _locks.setdefault(session_id, asyncio.Lock())
    if lock.locked():
        yield {"error": "сессия уже выполняет шаг — дождитесь его"}
        return
    async with lock:
        async with factory() as s:
            row = await store.get(s, session_id)
        if row.status != "active":
            yield {"done": True, "state": "finished", "status": row.status}
            return
        tokens: dict[str, dict[str, int]] = {}
        state: GraphState = "new"
        try:
            async with saver() as cp:
                graph = build(checkpointer=cp)
                config = _config(session_id)
                state = graph_state(await graph.aget_state(config))
                value = await _input(graph, config, state, action, reply, session_id)
                if value is _NOTHING:
                    yield {"done": True, "state": state, "status": "active"}
                    return
                if value is _FINISH_NEW:  # nothing asked yet: no graph to go through
                    async with factory.begin() as s:
                        summary = await store.finish(
                            s, session_id, "stopped", "завершена досрочно", settings
                        )
                    yield {"summary": summary, "status": "stopped"}
                    state = "finished"
                else:
                    deps = _deps(
                        factory, session_id, settings, make_writers(row), dict(row.prompts or {})
                    )
                    async for event in _stream(graph, value, deps, config, tokens):
                        yield event
                    state = graph_state(await graph.aget_state(config))
                if state == "finished":
                    await cp.adelete_thread(checkpoint.thread_id(session_id))
        except InterviewError as exc:
            yield {"error": str(exc)}
        except Exception as exc:  # the provider, the network: the step can be repeated
            yield {"error": _error_text(exc), "state": "pending"}
        finally:
            if tokens:
                saving = asyncio.create_task(_save_tokens(factory, session_id, tokens))
                _pending.add(saving)
                saving.add_done_callback(_pending.discard)
                with contextlib.suppress(Exception):
                    await asyncio.shield(saving)
        async with factory() as s:
            status = (await store.get(s, session_id)).status
        yield {"done": True, "state": state, "status": status}


async def _stream(
    graph: Any,
    value: Any,
    deps: Deps,
    config: RunnableConfig,
    tokens: dict[str, dict[str, int]],
) -> AsyncIterator[dict[str, Any]]:
    """The graph's run as events; the usage of its steps (§7.1) is summed into `tokens`."""
    async for mode, chunk in graph.astream(
        value, context=deps, config=config, stream_mode=["custom", "updates"]
    ):
        if mode == "custom":
            yield chunk
            continue
        for node, update in chunk.items():
            if isinstance(update, dict) and "tokens" in update:
                tokens.update(add_usage(tokens, update["tokens"]))
            for event in _events(node, update):
                yield event


_NOTHING: Any = object()
_FINISH_NEW: Any = object()


async def _input(
    graph: Any,
    config: RunnableConfig,
    state: GraphState,
    action: Action,
    reply: Reply | None,
    session_id: int,
) -> Any:
    """What to run the graph with for the action in this state; `_NOTHING` — nothing to run."""
    if action in ("answer", "dont_know"):
        if state != "waiting":
            raise InterviewError("сессия сейчас не ждёт ответа")
        return Command(resume=reply)
    if action == "finish":
        if state == "new":
            return _FINISH_NEW
        # From the pause or a failed step alike: as if the answer were «finish».
        await graph.aupdate_state(config, {"reply": {"finish": True}}, as_node="answer")
        return None
    if state == "new":
        initial: State = {"session_id": session_id, "tokens": {}}
        return initial
    if state == "pending":
        return None
    return _NOTHING  # waiting: the question is in the tables already


async def _save_tokens(
    factory: async_sessionmaker[AsyncSession], session_id: int, tokens: dict[str, dict[str, int]]
) -> None:
    async with factory.begin() as s:
        await store.add_tokens(s, session_id, tokens)


async def state_of(saver: Saver, row: InterviewSession) -> GraphState:
    if row.status != "active":
        return "finished"
    async with saver() as cp:
        graph = build(checkpointer=cp)
        return graph_state(await graph.aget_state(_config(row.id)))


async def drop_thread(saver: Saver, session_id: int) -> None:
    async with saver() as cp:
        await cp.adelete_thread(checkpoint.thread_id(session_id))


async def abandon_stale(
    factory: async_sessionmaker[AsyncSession], settings: InterviewSettings, saver: Saver
) -> None:
    async with factory.begin() as s:
        ids = await store.abandon_stale(s, parse_duration(settings.abandon_after))
    for session_id in ids:
        await drop_thread(saver, session_id)


def _error_text(exc: BaseException) -> str:
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__
