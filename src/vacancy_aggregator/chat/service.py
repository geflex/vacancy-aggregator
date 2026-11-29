"""Sending a chat message: context, presets, the stream and the feature commands (spec 045).

The route prepares a `Plan` (messages are in the database already), then streams NDJSON events.
Every outcome lands in the chat: a cancelled stream keeps the text as `stopped`, a provider error
as `error`. Feature commands call the existing services of 015/026/037 and never apply anything.
"""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date
from typing import Any, cast

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.chat import context, threads
from vacancy_aggregator.chat.commands import (
    CLEAR,
    EDITOR_TARGETS,
    EDITOR_TEXTS,
    HELP,
    MEMORY,
    help_text,
    parse_input,
)
from vacancy_aggregator.companies import registry as company_registry
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.models import ChatMessage, ChatThread, CvVariant, Vacancy
from vacancy_aggregator.domain import cover_letter_draft as draft_domain
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain import generations, llm_context, vacancies
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.llm import prompt as letter_prompt
from vacancy_aggregator.llm.client import stream
from vacancy_aggregator.llm.config import CHAT_KINDS, ChatCommand, ContextBlock, LlmConfig, Provider
from vacancy_aggregator.llm.protocols import (
    Delta,
    Failure,
    Request,
    Usage,
    build_request,
)
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.prompts import DEFAULT_PRESET_PROMPT, PromptMissing, get_library
from vacancy_aggregator.skills.registry import Registry
from vacancy_aggregator.tailor import service as tailor_service
from vacancy_aggregator.tailor.store import AdaptationNotFound

SessionFactory = async_sessionmaker[AsyncSession]

# Saves of finished messages survive the request's cancellation (as 015).
_pending: set[asyncio.Task[None]] = set()


class ChatUnavailable(Exception):
    """The command cannot run now: no resume, preset or key; the text says what to set up."""


class ChatInvalid(Exception):
    """An unknown command or an empty request."""


def _shown_commands(config: LlmConfig) -> list[ChatCommand]:
    """Commands of `/`: only the chat kinds, and only those marked `in_chat` (spec 055 §3.2)."""
    return [c for c in config.enabled_commands() if c.kind in CHAT_KINDS and c.chat_visible]


@dataclass(frozen=True)
class Ready:
    command: ChatCommand | None
    provider: Provider
    api_key: str
    model: str
    params: dict[str, Any]


@dataclass(frozen=True)
class Plan:
    thread_id: int
    assistant_id: int
    kind: str
    command_id: str | None
    user_message_id: int | None
    data: dict[str, Any]


def _resolve(
    config: LlmConfig,
    secrets: SecretStore,
    command: ChatCommand | None,
    *,
    provider_id: str | None = None,
    model: str | None = None,
    thread_provider: str | None = None,
    thread_model: str | None = None,
) -> Ready:
    """The provider, model and request body of a call (spec 055 §4.1, §7.2).

    A command's own provider/model win over the chat's choice; a `prompt` command may omit both
    and inherit it. The free chat uses the thread's choice or `defaults.chat`.
    """
    target_provider = (
        (command.provider if command is not None else None)
        or provider_id
        or thread_provider
        or (config.defaults.chat.provider if config.defaults.chat else None)
    )
    target_model = (
        (command.model if command is not None else None)
        or model
        or thread_model
        or (config.defaults.chat.model if config.defaults.chat else None)
    )
    if not target_provider or not target_model:
        raise ChatUnavailable(
            "Не выбрана модель: укажите провайдера и модель у поля ввода "
            "или добавьте их в «Настройки → LLM»."
        )
    provider = config.provider(target_provider)
    if provider is None:
        raise ChatUnavailable(f"Нет провайдера {target_provider!r}: проверьте «Настройки → LLM».")
    found = secrets.resolve(provider)
    if found is None:
        raise ChatUnavailable(f"Не задан ключ API провайдера {provider.title}: «Настройки → LLM».")
    return Ready(
        command,
        provider,
        found[0],
        target_model,
        config.request_params(target_provider, command),
    )


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value if v)
    text = str(value).strip()
    return text or None


def _salary(md: dict[str, Any]) -> str | None:
    start, end = md.get("salary_from"), md.get("salary_to")
    if start is None and end is None:
        return None
    if start is not None and end is not None and start != end:
        amount = f"{start} – {end}"
    elif start is not None:
        amount = f"от {start}"
    elif end is not None:
        amount = f"до {end}"
    else:
        amount = str(start)
    parts = [amount, _text(md.get("salary_currency")) or ""]
    if md.get("salary_period") not in (None, "month"):
        parts.append(str(md["salary_period"]))
    if md.get("salary_gross") is True:
        parts.append("gross")
    elif md.get("salary_gross") is False:
        parts.append("net")
    return " ".join(p for p in parts if p)


async def _vacancy_data(session: AsyncSession, vacancy: Vacancy) -> context.VacancyData:
    md = vacancy.effective_metadata or {}
    company = _text(md.get("company"))
    if company and (ref := (await company_registry.refs_of(session, [company])).get(company)):
        company = ref.name
    platform_skills = {str(name) for name in vacancy.platform_skills or []}
    skills: list[str] = []
    for item in md.get("skills") or []:
        name = item.get("name") if isinstance(item, dict) else item
        if not name:
            continue
        mark = "тег площадки" if str(name) in platform_skills else "из текста"
        skills.append(f"{name} ({mark})")
    return context.VacancyData(
        title=vacancy.effective_title,
        company=company,
        location=_text(md.get("place")) or _text(md.get("location")),
        work_format=_text(md.get("work_format")),
        employment=_text(md.get("employment")),
        salary=_salary(md),
        seniority=_text(md.get("seniority")),
        specialization=_text(md.get("specialization")),
        skills=skills,
        description=vacancy.effective_description or "",
    )


async def _vacancy_input(session: AsyncSession, vacancy: Vacancy) -> letter_prompt.VacancyInput:
    md = vacancy.effective_metadata or {}
    company = _text(md.get("company"))
    if company and (ref := (await company_registry.refs_of(session, [company])).get(company)):
        company = ref.name
    return letter_prompt.VacancyInput(
        title=vacancy.effective_title,
        company=company,
        description=vacancy.effective_description or "",
    )


async def _resume(
    session: AsyncSession, variant_id: int, registry: Registry
) -> tuple[Any, str, Any]:
    """The variant, its text without contacts and its language (spec 015 §4.1)."""
    try:
        variant = await cv_domain.get_variant(session, variant_id)
        _, _, resolution = await cv_domain.resolve_variant(session, variant, registry)
    except CvError as exc:
        raise ChatUnavailable("Вариант резюме не найден: выберите другой в шапке чата.") from exc
    if resolution.errors:
        raise ChatUnavailable(
            "В варианте резюме есть ошибки: исправьте их в редакторе или выберите другой."
        )
    return variant, letter_prompt.resume_text(resolution.cv), resolution.cv.lang


async def _profile(session: AsyncSession, registry: Registry) -> str:
    """The current profile in the resume text, without contacts (spec 051 §3.2).

    A general chat has no chosen resume by default: the profile is its resume layer."""
    try:
        row = await cv_domain.get_profile(session)
        profile = cv_domain.parse_profile(row.document)
    except CvError as exc:
        raise ChatUnavailable(
            "Профиль резюме не читается: проверьте его в «Резюме → Профиль»."
        ) from exc
    resolution = resolve(profile, {}, registry, date.today(), show_projects=True)
    return letter_prompt.resume_text(resolution.cv)


def _segment(rows: list[ChatMessage]) -> list[ChatMessage]:
    """Only what follows the last `/clear` goes to the model (spec 045 §3.5, §5.4)."""
    for index in range(len(rows) - 1, -1, -1):
        if rows[index].kind == "clear":
            return rows[index + 1 :]
    return rows


def _turns(rows: list[ChatMessage], *, current_id: int | None = None) -> list[context.Turn]:
    out: list[context.Turn] = []
    for row in rows:
        if current_id is not None and row.id != current_id:
            continue
        if row.role == "user":
            out.append(context.Turn("user", row.content or "Выполни инструкцию"))
        elif (
            row.role == "assistant"
            and row.kind in ("text", "cover_letter")
            and row.status != "error"
        ):
            out.append(context.Turn("assistant", row.content))
    return out


def _blocks(
    kinds: list[str],
    *,
    vacancy: context.VacancyData | None,
    resume: str | None,
    draft: str | None,
) -> list[context.Block]:
    text: dict[str, str | None] = {
        "vacancy": vacancy.text() if vacancy else None,
        "resume": resume,
        "draft": draft,
    }
    return [context.Block(cast(ContextBlock, kind), text.get(kind)) for kind in kinds]


async def _assistant(
    session: AsyncSession,
    thread: ChatThread,
    *,
    parent_id: int,
    kind: str,
    command_id: str | None,
    ready: Ready | None = None,
    system: str = "",
    context_meta: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    artifact: dict[str, Any] | None = None,
    content: str = "",
    status: str = "running",
) -> ChatMessage:
    return await threads.append(
        session,
        thread,
        parent_id=parent_id,
        role="assistant",
        kind=kind,
        content=content,
        status=status,
        command_id=command_id,
        provider_id=ready.provider.id if ready else None,
        model=ready.model if ready else None,
        params=params if params is not None else (ready.params if ready else None),
        system_prompt=system,
        context=context_meta,
        artifact=artifact,
    )


def _drafter_exists(draft: Any | None) -> bool:
    return draft is not None and bool((draft.text or "").strip())


async def prepare(
    factory: SessionFactory,
    *,
    llm: LlmConfig,
    secrets: SecretStore,
    registry: Registry,
    thread_id: int,
    content: str | None = None,
    command: str | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    parent_id: int | None = None,
    regenerate_message_id: int | None = None,
) -> Plan:
    """Checks the command, writes the user's message and the assistant's placeholder."""
    async with factory.begin() as session:
        thread = await threads.get(session, thread_id)
        # `vacancy` — the owner of the chat, `context_vacancy` — what its blocks see (spec 051).
        vacancy: Vacancy | None = None
        if thread.vacancy_id is not None:
            vacancy = await vacancies.find(session, thread.vacancy_id)
            if vacancy is None:
                raise ChatInvalid("вакансия не найдена")
        context_vacancy = vacancy
        if context_vacancy is None and thread.context_vacancy_id is not None:
            context_vacancy = await vacancies.find(session, thread.context_vacancy_id)

        command_id: str | None
        source_message: ChatMessage | None = None
        assistant_parent: int | None
        user_message: ChatMessage | None = None
        if regenerate_message_id is not None:
            source_message = await threads.get_message(session, thread.id, regenerate_message_id)
            if source_message.role != "assistant" or source_message.parent_id is None:
                raise ChatInvalid("повторить можно только ответ ассистента")
            user_message = await threads.get_message(session, thread.id, source_message.parent_id)
            command_id = user_message.command_id
            text = user_message.content
            assistant_parent = user_message.id
        else:
            parsed = parse_input(content or "") if parent_id is None else None
            if parsed is not None:
                command_id, text = parsed.command_id, parsed.text
            else:
                command_id = (command or "").strip() or None
                text = (content or "").strip()
            if parent_id is not None:
                original = await threads.get_message(session, thread.id, parent_id)
                if original.role != "user":
                    raise ChatInvalid("изменить можно только своё сообщение")
                if command_id is None:
                    command_id = original.command_id
                parent = original.parent_id
            else:
                current = await threads.leaf(session, thread)
                parent = current.id if current else None
            if command_id is None and not text:
                raise ChatInvalid("пустой запрос")
            if command_id in EDITOR_TARGETS:
                # A built-in editor (spec 053 §3.3): a note in the feed, no user message, no model.
                kind = "memory" if command_id == MEMORY else "profile_extra"
                note = await threads.note(session, thread, EDITOR_TEXTS[command_id], kind=kind)
                note.artifact = {"target": EDITOR_TARGETS[command_id]}
                await session.flush()
                return Plan(
                    thread.id,
                    note.id,
                    kind,
                    None,
                    None,
                    {"target": EDITOR_TARGETS[command_id], "seed": text},
                )
            if command_id == CLEAR:
                note = await threads.clear(session, thread)
                return Plan(thread.id, note.id, "clear", None, None, {})
            if command_id == HELP:
                note = await threads.note(
                    session,
                    thread,
                    help_text(_shown_commands(llm)),
                    kind=HELP,
                )
                return Plan(thread.id, note.id, "help", None, None, {})
            user_message = await threads.append(
                session,
                thread,
                parent_id=parent,
                role="user",
                kind="text",
                content=text,
                command_id=command_id,
            )
            assistant_parent = user_message.id

        if command_id == CLEAR:
            note = await threads.clear(session, thread)
            return Plan(thread.id, note.id, "clear", None, None, {})
        if command_id == HELP:
            note = await threads.note(session, thread, help_text(_shown_commands(llm)), kind=HELP)
            return Plan(thread.id, note.id, "help", None, None, {})

        cmd: ChatCommand | None = None
        if command_id is not None:
            cmd = llm.command(command_id)
            if cmd is None or not cmd.enabled:
                raise ChatInvalid(f"неизвестная или отключённая команда /{command_id}")
        if cmd is not None and cmd.kind == "feed_review":
            raise ChatUnavailable("Разбор ленты запускается кнопкой «Разобрать» в ленте.")
        # Feature commands open the vacancy's screens and create its records (spec 051 §3.3).
        if cmd is not None and cmd.kind != "prompt" and vacancy is None:
            raise ChatUnavailable("команда доступна только в чате по вакансии")

        assert user_message is not None or regenerate_message_id is not None
        if user_message is None:
            raise ChatInvalid("сообщение не найдено")
        vacancy_data = (
            await _vacancy_data(session, context_vacancy) if context_vacancy is not None else None
        )
        draft = (
            await draft_domain.get(session, context_vacancy.id)
            if context_vacancy is not None
            else None
        )

        if cmd is None:
            # A general chat always has its resume layer: the profile when no variant is chosen.
            if thread.vacancy_id is None:
                kinds = ["resume"] + (["vacancy"] if context_vacancy is not None else [])
            else:
                kinds = ["vacancy", "resume"] if thread.cv_variant_id else ["vacancy"]
            return await _prepare_text(
                session,
                thread,
                user_message,
                assistant_parent=assistant_parent,
                vacancy_data=vacancy_data,
                draft=draft,
                llm=llm,
                secrets=secrets,
                registry=registry,
                command_prompt=None,
                kinds=kinds,
                history=True,
                provider_id=provider_id,
                model=model,
                regenerate=regenerate_message_id is not None,
                profile_extra=True,
            )
        if cmd.kind == "prompt":
            if context_vacancy is None and any(k in ("vacancy", "draft") for k in cmd.context):
                raise ChatUnavailable("выберите вакансию в шапке чата")
            prompt = get_library().get(cmd.prompt or "")
            if prompt is None:
                raise ChatInvalid(
                    f"у команды /{cmd.id} нет промпта {cmd.prompt!r}: "
                    "проверьте «Настройки → Промпты»"
                )
            return await _prepare_text(
                session,
                thread,
                user_message,
                assistant_parent=assistant_parent,
                vacancy_data=vacancy_data,
                draft=draft,
                llm=llm,
                secrets=secrets,
                registry=registry,
                command_prompt=prompt.text,
                kinds=[kind for kind in cmd.context if kind != "profile-extra"],
                history=cmd.history,
                provider_id=provider_id,
                model=model,
                command=cmd,
                regenerate=regenerate_message_id is not None,
                command_id=cmd.id,
                profile_extra="profile-extra" in cmd.context,
            )
        if cmd.kind == "cover_letter":
            assert vacancy is not None
            return await _prepare_letter(
                session,
                thread,
                user_message,
                assistant_parent=assistant_parent,
                vacancy=vacancy,
                cmd=cmd,
                provider_id=provider_id,
                model=model,
                llm=llm,
                secrets=secrets,
                registry=registry,
                regenerate=regenerate_message_id is not None,
            )
        if cmd.kind == "tailor":
            assert vacancy is not None
            return await _prepare_tailor(
                session,
                thread,
                user_message,
                assistant_parent=assistant_parent,
                vacancy=vacancy,
                cmd=cmd,
                llm=llm,
                secrets=secrets,
                registry=registry,
                regenerate=regenerate_message_id is not None,
            )
        # interview: only a card with the link to the existing session dialog (spec §7.4)
        assert vacancy is not None
        stored = await llm_context.get(session)
        memory = stored.effective_memory()
        extra = stored.effective_profile_extra("interview")
        card = await _assistant(
            session,
            thread,
            parent_id=assistant_parent,
            kind="interview",
            command_id=cmd.id,
            content="Подготовка к собеседованию: темы по вакансии и тренировочная сессия.",
            status="done",
            context_meta={
                "memory": context.memory_used(memory).as_dict(),
                "profile_extra": context.profile_used(extra).as_dict(),
            },
            artifact={
                "vacancy_id": vacancy.id,
                "command_id": cmd.id,
                "wishes": (user_message.content or "").strip(),
            },
        )
        return Plan(
            thread.id,
            card.id,
            "interview",
            cmd.id,
            None if regenerate_message_id is not None else user_message.id,
            {},
        )


async def _prepare_text(
    session: AsyncSession,
    thread: ChatThread,
    user_message: ChatMessage,
    *,
    assistant_parent: int,
    vacancy_data: context.VacancyData | None,
    draft: Any,
    llm: LlmConfig,
    secrets: SecretStore,
    registry: Registry,
    command_prompt: str | None,
    kinds: list[str],
    history: bool,
    provider_id: str | None,
    model: str | None,
    command: ChatCommand | None = None,
    regenerate: bool,
    command_id: str | None = None,
    profile_extra: bool = False,
) -> Plan:
    ready = _resolve(
        llm,
        secrets,
        command,
        provider_id=provider_id,
        model=model,
        thread_provider=thread.provider_id,
        thread_model=thread.model,
    )
    resume_text: str | None = None
    if "resume" in kinds:
        if thread.cv_variant_id is not None:
            _, resume_text, _ = await _resume(session, thread.cv_variant_id, registry)
        elif thread.vacancy_id is None:
            resume_text = await _profile(session, registry)
    blocks = _blocks(
        kinds,
        vacancy=vacancy_data,
        resume=resume_text,
        draft=(draft.text if draft is not None else None),
    )
    # The memory goes to every chat; the extra profile only when its box is on (spec 053 §3.4).
    stored = await llm_context.get(session)
    memory = stored.effective_memory()
    extra = stored.effective_profile_extra("chats") if profile_extra else None
    if extra:
        blocks.append(context.Block("profile-extra", extra))
    rows = _segment(await threads.path_to(session, user_message))
    turns = _turns(rows, current_id=user_message.id if not history else None)
    assembled = context.assemble(
        command=command_prompt,
        blocks=blocks,
        limits=llm.limits,
        turns=turns,
        memory=memory,
    )
    if not assembled.messages:
        raise ChatInvalid("пустой запрос")
    request = build_request(
        ready.provider,
        ready.api_key,
        ready.model,
        ready.params,
        assembled.system,
        "",
        messages=[(turn.role, turn.text) for turn in assembled.messages],
    )
    meta = {
        "blocks": assembled.blocks,
        "history_sent": assembled.history_sent,
        "history_dropped": assembled.history_dropped,
        "memory": assembled.memory.as_dict(),
        "profile_extra": assembled.profile_extra.as_dict(),
    }
    assistant = await _assistant(
        session,
        thread,
        parent_id=assistant_parent,
        kind="text",
        command_id=command_id,
        ready=ready,
        system=assembled.system,
        context_meta=meta,
        params=request.sent_params(),
    )
    return Plan(
        thread.id,
        assistant.id,
        "text",
        command_id,
        None if regenerate else user_message.id,
        {"request": request, "provider": ready.provider},
    )


async def _prepare_letter(
    session: AsyncSession,
    thread: ChatThread,
    user_message: ChatMessage,
    *,
    assistant_parent: int,
    vacancy: Vacancy,
    cmd: ChatCommand,
    provider_id: str | None,
    model: str | None,
    llm: LlmConfig,
    secrets: SecretStore,
    registry: Registry,
    regenerate: bool = False,
) -> Plan:
    if thread.cv_variant_id is None:
        raise ChatUnavailable(
            "Нужен вариант резюме: выберите его в шапке чата или создайте под эту вакансию."
        )
    variant, resume_text, variant_lang = await _resume(session, thread.cv_variant_id, registry)
    ready = _resolve(
        llm,
        secrets,
        cmd,
        provider_id=provider_id,
        model=model,
        thread_provider=thread.provider_id,
        thread_model=thread.model,
    )
    lang = cmd.lang if cmd.lang in ("ru", "en") else variant_lang
    try:
        system = get_library().text(cmd.prompt, DEFAULT_PRESET_PROMPT)
    except PromptMissing as exc:
        raise ChatUnavailable(str(exc)) from exc
    stored = await llm_context.get(session)
    memory = stored.effective_memory()
    extra = stored.effective_profile_extra("cover_letter")
    user = letter_prompt.user_prompt(
        await _vacancy_input(session, vacancy),
        resume_text,
        lang,
        (user_message.content or "").strip() or None,
        memory,
        extra,
    )
    request = build_request(ready.provider, ready.api_key, ready.model, ready.params, system, user)
    record: dict[str, Any] = {
        "vacancy_id": vacancy.id,
        "cv_variant_id": variant.id,
        "resume_mode": "variant",
        "command_id": cmd.id,
        "prompt_id": cmd.prompt,
        "provider_id": ready.provider.id,
        "protocol": ready.provider.protocol,
        "model": ready.model,
        "params": request.sent_params(),
        "system_prompt": system,
        "user_prompt": user,
        "lang": lang,
    }
    generation = await generations.start(session, **record)
    existing = await draft_domain.get(session, vacancy.id)
    assistant = await _assistant(
        session,
        thread,
        parent_id=assistant_parent,
        kind="cover_letter",
        command_id=cmd.id,
        ready=ready,
        system=system,
        context_meta={
            "blocks": ["vacancy", "resume"],
            "memory": context.memory_used(memory).as_dict(),
            "profile_extra": context.profile_used(extra).as_dict(),
        },
        params=request.sent_params(),
        artifact={
            "generation_id": generation.id,
            "draft_updated": False,
            "draft_exists": _drafter_exists(existing),
        },
    )
    return Plan(
        thread.id,
        assistant.id,
        "cover_letter",
        cmd.id,
        None if regenerate else user_message.id,
        {
            "request": request,
            "provider": ready.provider,
            "generation_id": generation.id,
            "vacancy_id": vacancy.id,
            "variant_id": variant.id,
            "lang": lang,
        },
    )


async def _tailor_variant(
    session: AsyncSession, thread: ChatThread, vacancy: Vacancy, selected: CvVariant
) -> CvVariant:
    """The variant to tailor: the selected one if it is bound to the vacancy (spec 045 §7.1).

    Otherwise its child under this vacancy is created — the selected resume itself stays as it is —
    and the chat switches to the child, so the next command works with it."""
    if selected.vacancy_id == vacancy.id:
        return selected
    info = await _vacancy_input(session, vacancy)
    name = f"{info.company} — {info.title}" if info.company else info.title
    taken = set(await session.scalars(select(CvVariant.name)))
    unique, number = name, 2
    while unique in taken:
        unique, number = f"{name} ({number})", number + 1
    variant = await cv_domain.create_variant(
        session, unique, parent_id=selected.id, vacancy_id=vacancy.id
    )
    await threads.patch(session, thread, fields={"cv_variant_id": variant.id})
    return variant


async def _prepare_tailor(
    session: AsyncSession,
    thread: ChatThread,
    user_message: ChatMessage,
    *,
    assistant_parent: int,
    vacancy: Vacancy,
    cmd: ChatCommand,
    llm: LlmConfig,
    secrets: SecretStore,
    registry: Registry,
    regenerate: bool = False,
) -> Plan:
    if thread.cv_variant_id is None:
        raise ChatUnavailable("Нужен вариант резюме: выберите его в шапке чата.")
    selected, _, _ = await _resume(session, thread.cv_variant_id, registry)
    variant = await _tailor_variant(session, thread, vacancy, selected)
    try:
        prepared = tailor_service.prepare(llm, secrets, cmd.id)
    except tailor_service.TailorUnavailable as exc:
        raise ChatUnavailable(str(exc)) from exc
    suggest = prepared.steps["suggest"]
    stored = await llm_context.get(session)
    memory = stored.effective_memory()
    extra = stored.effective_profile_extra("tailor")
    assistant = await _assistant(
        session,
        thread,
        parent_id=assistant_parent,
        kind="tailor",
        command_id=cmd.id,
        ready=Ready(
            cmd,
            prepared.provider,
            prepared.api_key,
            suggest.model,
            suggest.params,
        ),
        context_meta={
            "memory": context.memory_used(memory).as_dict(),
            "profile_extra": context.profile_used(extra).as_dict(),
        },
    )
    return Plan(
        thread.id,
        assistant.id,
        "tailor",
        cmd.id,
        None if regenerate else user_message.id,
        {
            "variant_id": variant.id,
            "registry": registry,
            "ready": prepared,
            "writer": tailor_service.writer_for(prepared),
            "wishes": (user_message.content or "").strip() or None,
            "memory": memory,
            "profile_extra": extra,
        },
    )


# --- streaming -----------------------------------------------------------------------------------


def _line(payload: dict[str, Any]) -> bytes:
    import json

    return (json.dumps(payload, ensure_ascii=False, default=str) + "\n").encode()


async def stream_plan(
    factory: SessionFactory, http: httpx.AsyncClient, plan: Plan
) -> AsyncIterator[bytes]:
    """NDJSON: the user's message, the assistant's id, `delta`s, then `done`/`error`."""
    if plan.kind in ("memory", "profile_extra"):
        # The editor opens at once; `seed` is not stored, a reload does not bring it back.
        yield _line({"open": plan.data["target"], "seed": plan.data.get("seed") or ""})
    if plan.user_message_id is not None:
        async with factory() as session:
            row = await threads.get_message(session, plan.thread_id, plan.user_message_id)
            yield _line({"user_message": await threads.message_payload(session, row)})
    yield _line({"assistant_message_id": plan.assistant_id})
    if plan.kind == "tailor":
        async for event in _tailor_events(factory, plan):
            yield _line(event)
        return
    if plan.kind in ("text", "cover_letter"):
        async for event in _llm_events(factory, http, plan):
            yield _line(event)
        return
    async with factory() as session:
        row = await threads.get_message(session, plan.thread_id, plan.assistant_id)
        yield _line({"done": True, "message": await threads.message_payload(session, row)})


async def _tailor_events(factory: SessionFactory, plan: Plan) -> AsyncIterator[dict[str, Any]]:
    data = plan.data
    started = time.monotonic()
    adaptation = None
    error: str | None = None
    variant_id = data["variant_id"]
    try:
        async with factory.begin() as session:
            variant = await cv_domain.get_variant(session, variant_id)
            adaptation = await tailor_service.generate(
                session,
                variant,
                data["registry"],
                data["ready"],
                data["writer"],
                wishes=data["wishes"],
                memory=data.get("memory"),
                profile_extra=data.get("profile_extra"),
            )
    except (CvError, AdaptationNotFound) as exc:
        error = str(exc)
    except Exception as exc:  # the provider, the schema: the error is in the row already
        error = str(exc) or exc.__class__.__name__
    duration = round((time.monotonic() - started) * 1000)
    async with factory.begin() as session:
        row = await threads.get_message(session, plan.thread_id, plan.assistant_id)
        if adaptation is not None and adaptation.status == "pending":
            row.status = "done"
            row.content = f"Предложений: {len(adaptation.suggestions or [])}"
            row.artifact = {"adaptation_id": adaptation.id, "variant_id": variant_id}
            row.input_tokens = adaptation.input_tokens
            row.output_tokens = adaptation.output_tokens
            row.duration_ms = adaptation.duration_ms or duration
            row.system_prompt = adaptation.system_prompt
            row.params = adaptation.params or {}
            row.command_id = adaptation.command_id
            row.provider_id = adaptation.provider_id
            row.model = adaptation.model
            status, message_error = "done", None
        else:
            row.status = "error"
            row.error = error or (adaptation.error if adaptation is not None else None)
            message_error = row.error
            status = "error"
        payload = await threads.message_payload(session, row)
    if status == "done":
        yield {"status": "done", "done": True, "message": payload}
    else:
        yield {"error": message_error or "не удалось адаптировать резюме", "message": payload}


async def _llm_events(
    factory: SessionFactory, http: httpx.AsyncClient, plan: Plan
) -> AsyncIterator[dict[str, Any]]:
    data = plan.data
    provider: Provider = data["provider"]
    request: Request = data["request"]
    parts: list[str] = []
    usage = Usage()
    status, error = "stopped", None
    started = time.monotonic()
    try:
        async for event in stream(http, provider.protocol, request):
            if isinstance(event, Delta):
                parts.append(event.text)
                yield {"delta": event.text}
            elif isinstance(event, Usage):
                usage = Usage(
                    input_tokens=(
                        event.input_tokens if event.input_tokens is not None else usage.input_tokens
                    ),
                    output_tokens=(
                        event.output_tokens
                        if event.output_tokens is not None
                        else usage.output_tokens
                    ),
                )
            elif isinstance(event, Failure):
                status, error = "error", event.message
                break
        else:
            status = "done"
    finally:
        output = "".join(parts)
        duration = round((time.monotonic() - started) * 1000)
        save = asyncio.create_task(_save_llm(factory, plan, output, status, error, usage, duration))
        _pending.add(save)
        save.add_done_callback(_pending.discard)
        await asyncio.shield(save)
    async with factory() as session:
        row = await threads.get_message(session, plan.thread_id, plan.assistant_id)
        payload = await threads.message_payload(session, row)
    if status == "done":
        yield {"done": True, "message": payload, "usage": usage.__dict__}
    else:
        yield {"error": error or "поток оборван", "message": payload}


async def _save_llm(
    factory: SessionFactory,
    plan: Plan,
    output: str,
    status: str,
    error: str | None,
    usage: Usage,
    duration_ms: int,
) -> None:
    async with factory.begin() as session:
        row = await threads.get_message(session, plan.thread_id, plan.assistant_id)
        row.content = output
        row.status = status
        row.error = error
        row.input_tokens = usage.input_tokens
        row.output_tokens = usage.output_tokens
        row.duration_ms = duration_ms
        if plan.kind != "cover_letter":
            return
        generation_id = plan.data["generation_id"]
        await generations.finish(
            session,
            generation_id,
            output=output,
            status=status,
            error=error,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            duration_ms=duration_ms,
        )
        if status == "error" or not output.strip():
            return
        existing = await draft_domain.get(session, plan.data["vacancy_id"])
        updated = False
        if not _drafter_exists(existing):
            await draft_domain.upsert(
                session,
                plan.data["vacancy_id"],
                text=output,
                lang=plan.data["lang"],
                cv_variant_id=plan.data["variant_id"],
                source="generation",
                generation_id=generation_id,
            )
            updated = True
        row.artifact = {
            **(row.artifact or {}),
            "draft_updated": updated,
            "draft_exists": _drafter_exists(existing) or updated,
        }


async def activate(factory: SessionFactory, thread_id: int, message_id: int) -> None:
    async with factory.begin() as session:
        thread = await threads.get(session, thread_id)
        await threads.activate(session, thread, message_id)


async def save_draft(
    factory: SessionFactory, thread_id: int, message_id: int, registry: Registry
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Saves a free assistant answer as the letter draft (spec §7.5)."""
    async with factory.begin() as session:
        thread = await threads.get(session, thread_id)
        # A general chat saves into its context vacancy (spec 051 §3.3 p. 5).
        vacancy_id = thread.vacancy_id or thread.context_vacancy_id
        if vacancy_id is None:
            raise ChatInvalid("у чата нет вакансии")
        message = await threads.get_message(session, thread_id, message_id)
        if message.role != "assistant" or message.kind not in ("text", "cover_letter"):
            raise ChatInvalid("сохранить как черновик можно только ответ ассистента с текстом")
        if message.status == "error":
            raise ChatInvalid("нельзя сохранить ответ с ошибкой")
        existing = await draft_domain.get(session, vacancy_id)
        lang = existing.lang if existing is not None else "ru"
        if existing is None and thread.cv_variant_id is not None:
            try:
                _, _, lang = await _resume(session, thread.cv_variant_id, registry)
            except ChatUnavailable:
                lang = "ru"
        draft = await draft_domain.upsert(
            session,
            vacancy_id,
            text=message.content,
            lang=lang,
            cv_variant_id=thread.cv_variant_id,
            source="generation" if message.kind == "cover_letter" else "chat",
            generation_id=(
                (message.artifact or {}).get("generation_id")
                if message.kind == "cover_letter"
                else None
            ),
        )
        message.artifact = {**(message.artifact or {}), "draft": True}
        await session.flush()
        draft_out = _draft_payload(draft) if draft is not None else None
        message_out = await threads.message_payload(session, message)
    return draft_out, message_out


def _draft_payload(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "text": row.text,
        "lang": row.lang,
        "cv_variant_id": row.cv_variant_id,
        "source": row.source,
        "generation_id": row.generation_id,
        "updated_at": row.updated_at,
    }


__all__ = [
    "ChatInvalid",
    "ChatUnavailable",
    "Plan",
    "activate",
    "prepare",
    "save_draft",
    "stream_plan",
]
