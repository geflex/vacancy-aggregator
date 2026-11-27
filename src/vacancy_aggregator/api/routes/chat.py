"""The vacancy chat (spec 045 §9): config, chats, messages, branches, draft saving."""

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from vacancy_aggregator.api.deps import (
    ChatStoreDep,
    LlmHttpDep,
    LlmStoreDep,
    SecretStoreDep,
    SessionDep,
    SessionFactoryDep,
    SkillStoreDep,
)
from vacancy_aggregator.api.schemas import (
    ChatActivate,
    ChatCommandIO,
    ChatCommandOut,
    ChatConfigOut,
    ChatConfigWrite,
    ChatCreate,
    ChatDetail,
    ChatMessageDetail,
    ChatOut,
    ChatPatch,
    ChatRegenerate,
    ChatSend,
    DraftOut,
    DraftSaved,
)
from vacancy_aggregator.chat import context, service, threads
from vacancy_aggregator.chat.config import (
    ChatCommand,
    ChatConfig,
    ChatConfigError,
    config_data,
    parse_chat_config,
)
from vacancy_aggregator.chat.store import ChatConfigStore
from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.domain import vacancies

router = APIRouter(tags=["chat"])

INVALID = "chat.yaml не сохранён"


def _invalid(errors: list[str]) -> HTTPException:
    return HTTPException(422, {"message": INVALID, "errors": errors})


def _unavailable(command: ChatCommand, llm: Any) -> str | None:
    """Only a disappeared preset/provider: keys and the resume are checked per chat (§4.6)."""
    if command.kind == "feed_review":
        if command.provider and llm.provider(command.provider) is None:
            return f"нет провайдера {command.provider!r}"
        if not command.provider or not command.model:
            return "не заданы провайдер или модель"
        return None
    preset = command.preset
    if not preset:
        return None
    if command.kind == "tailor" and llm.tailor_preset(preset) is None:
        return f"нет пресета адаптации {preset!r}"
    if command.kind == "interview" and llm.interview_preset(preset) is None:
        return f"нет пресета подготовки {preset!r}"
    if command.kind in ("prompt", "cover_letter") and llm.preset(preset) is None:
        return f"нет пресета {preset!r}"
    return None


def _config_out(store: ChatConfigStore, llm: Any) -> ChatConfigOut:
    config = store.load()
    return ChatConfigOut(
        default_preset=config.default_preset,
        commands=[
            ChatCommandOut(
                **ChatCommandIO(**c.model_dump()).model_dump(),
                unavailable=_unavailable(c, llm),
            )
            for c in config.commands
        ],
        limits=config.limits,
        errors=store.errors,
        version=store.version(),
        default_prompt=context.BASE_PROMPT,
    )


def _cross_check(config: ChatConfig, llm: Any) -> list[str]:
    errors: list[str] = []
    if config.default_preset and llm.preset(config.default_preset) is None:
        errors.append(f"default_preset: нет пресета {config.default_preset!r}")
    for command in config.commands:
        problem = _unavailable(command, llm)
        if problem:
            errors.append(f"commands.{command.id}: {problem}")
    return errors


@router.get("/chat/config", response_model=ChatConfigOut)
async def get_config(store: ChatStoreDep, llm: LlmStoreDep) -> ChatConfigOut:
    return _config_out(store, llm.load())


@router.put("/chat/config", response_model=ChatConfigOut)
async def save_config(
    body: ChatConfigWrite, store: ChatStoreDep, llm: LlmStoreDep
) -> ChatConfigOut:
    config = ChatConfig(
        default_preset=body.default_preset or None,
        commands=[ChatCommand(**c.model_dump()) for c in body.commands],
        limits=body.limits,
    )
    try:
        store.check_version(body.version)
        parse_chat_config(config.model_dump())
        if errors := _cross_check(config, llm.load()):
            raise _invalid(errors)
        store.save(config_data(config))
    except StaleConfigError as exc:
        raise HTTPException(
            409,
            {
                "message": "chat.yaml изменился после открытия страницы",
                "errors": ["Загрузите настройки заново и повторите правку."],
                "stale": True,
            },
        ) from exc
    except ChatConfigError as exc:
        raise _invalid(exc.errors) from exc
    return _config_out(store, llm.load())


def _chat_out(row: threads.ThreadRow) -> ChatOut:
    return ChatOut(**threads.thread_dict(row))


async def _vacancy(session: Any, vacancy_id: int) -> Any:
    vacancy = await vacancies.find(session, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, "вакансия не найдена")
    return vacancy


@router.get("/vacancies/{vacancy_id}/chats", response_model=list[ChatOut])
async def list_vacancy_chats(session: SessionDep, vacancy_id: int) -> list[ChatOut]:
    await _vacancy(session, vacancy_id)
    return [_chat_out(row) for row in await threads.list_(session, vacancy_id)]


@router.get("/chats", response_model=list[ChatOut])
async def list_chats(session: SessionDep, vacancy: str | None = None) -> list[ChatOut]:
    """The list of both chat screens (issue #211): `vacancy=all` (default), `none` or an id."""
    if vacancy in (None, "", "all"):
        rows = await threads.list_all(session)
    elif vacancy == "none":
        rows = await threads.list_(session, None)
    else:
        try:
            vacancy_id = int(vacancy)
        except ValueError as exc:
            raise HTTPException(422, "vacancy: all, none или id вакансии") from exc
        rows = await threads.list_(session, vacancy_id)
    return [_chat_out(row) for row in rows]


def _created_chat_out(thread: Any, vacancy_title: str | None) -> ChatOut:
    return ChatOut(
        id=thread.id,
        vacancy_id=thread.vacancy_id,
        context_vacancy_id=thread.context_vacancy_id,
        title=thread.title,
        vacancy_title=vacancy_title,
        cv_variant_id=thread.cv_variant_id,
        preset_id=thread.preset_id,
        created_at=thread.created_at,
        updated_at=thread.updated_at,
        message_count=0,
        last_message=None,
    )


@router.post("/chats", response_model=ChatOut, status_code=201)
async def create_general_chat(session: SessionDep, body: ChatCreate) -> ChatOut:
    if body.context_vacancy_id is not None:
        await _vacancy(session, body.context_vacancy_id)
    thread = await threads.create(
        session,
        None,
        cv_variant_id=body.cv_variant_id,
        preset_id=body.preset_id,
        context_vacancy_id=body.context_vacancy_id,
    )
    return _created_chat_out(thread, None)


@router.post("/vacancies/{vacancy_id}/chats", response_model=ChatOut, status_code=201)
async def create_chat(session: SessionDep, vacancy_id: int, body: ChatCreate) -> ChatOut:
    vacancy = await _vacancy(session, vacancy_id)
    thread = await threads.create(
        session, vacancy_id, cv_variant_id=body.cv_variant_id, preset_id=body.preset_id
    )
    return _created_chat_out(thread, vacancy.effective_title)


async def _context_vacancy_title(session: Any, thread: Any) -> str | None:
    if thread.context_vacancy_id is None:
        return None
    vacancy = await vacancies.find(session, thread.context_vacancy_id)
    return vacancy.effective_title if vacancy else None


@router.get("/chats/{chat_id}", response_model=ChatDetail)
async def get_chat(session: SessionDep, chat_id: int) -> ChatDetail:
    try:
        thread = await threads.get(session, chat_id)
    except threads.ChatNotFound as exc:
        raise HTTPException(404, "чат не найден") from exc
    vacancy = await vacancies.find(session, thread.vacancy_id) if thread.vacancy_id else None
    data = await threads.detail(
        session,
        thread,
        vacancy.effective_title if vacancy else None,
        await _context_vacancy_title(session, thread),
    )
    return ChatDetail(**data)


@router.patch("/chats/{chat_id}", response_model=ChatOut)
async def patch_chat(session: SessionDep, chat_id: int, body: ChatPatch) -> ChatOut:
    try:
        thread = await threads.get(session, chat_id)
    except threads.ChatNotFound as exc:
        raise HTTPException(404, "чат не найден") from exc
    fields: dict[str, Any] = {}
    if "title" in body.model_fields_set:
        title = (body.title or "").strip()
        if not title:
            raise HTTPException(422, "название чата пустое")
        fields["title"] = title
    if "cv_variant_id" in body.model_fields_set:
        fields["cv_variant_id"] = body.cv_variant_id
    if "preset_id" in body.model_fields_set:
        fields["preset_id"] = body.preset_id
    if "context_vacancy_id" in body.model_fields_set:
        if thread.vacancy_id is not None:
            raise HTTPException(422, "у чата по вакансии контекст — его вакансия")
        if body.context_vacancy_id is not None:
            await _vacancy(session, body.context_vacancy_id)
        fields["context_vacancy_id"] = body.context_vacancy_id
    if fields:
        await threads.patch(session, thread, fields=fields)
    rows = await threads.list_(session, thread.vacancy_id)
    row = next((r for r in rows if r.thread.id == thread.id), None)
    return (
        _chat_out(row)
        if row
        else ChatOut(
            id=thread.id,
            vacancy_id=thread.vacancy_id,
            context_vacancy_id=thread.context_vacancy_id,
            title=thread.title,
            cv_variant_id=thread.cv_variant_id,
            preset_id=thread.preset_id,
            created_at=thread.created_at,
            updated_at=thread.updated_at,
            message_count=0,
            last_message=None,
        )
    )


@router.delete("/chats/{chat_id}", status_code=204)
async def delete_chat(session: SessionDep, chat_id: int) -> None:
    try:
        await threads.delete_(session, chat_id)
    except threads.ChatNotFound as exc:
        raise HTTPException(404, "чат не найден") from exc


@router.get("/chats/{chat_id}/messages/{message_id}", response_model=ChatMessageDetail)
async def get_message(session: SessionDep, chat_id: int, message_id: int) -> ChatMessageDetail:
    try:
        row = await threads.get_message(session, chat_id, message_id)
    except threads.MessageNotFound as exc:
        raise HTTPException(404, "сообщение не найдено") from exc
    return ChatMessageDetail(**await threads.message_detail(session, row))


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, threads.ChatNotFound | threads.MessageNotFound):
        return HTTPException(404, "чат или сообщение не найдены")
    if isinstance(exc, service.ChatUnavailable):
        return HTTPException(409, str(exc))
    return HTTPException(422, str(exc))


@router.post("/chats/{chat_id}/messages")
async def send_message(
    factory: SessionFactoryDep,
    llm: LlmStoreDep,
    chat: ChatStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
    http: LlmHttpDep,
    chat_id: int,
    body: ChatSend,
) -> StreamingResponse:
    try:
        plan = await service.prepare(
            factory,
            llm=llm.load(),
            chat=chat.load(),
            secrets=secrets,
            registry=skills.load(),
            thread_id=chat_id,
            content=body.content,
            command=body.command,
            preset_id=body.preset_id,
            parent_id=body.parent_id,
        )
    except (
        service.ChatInvalid,
        service.ChatUnavailable,
        threads.ChatNotFound,
        threads.MessageNotFound,
    ) as exc:
        raise _http(exc) from exc
    return _stream(factory, http, plan)


@router.post("/chats/{chat_id}/regenerate")
async def regenerate(
    factory: SessionFactoryDep,
    llm: LlmStoreDep,
    chat: ChatStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
    http: LlmHttpDep,
    chat_id: int,
    body: ChatRegenerate,
) -> StreamingResponse:
    try:
        plan = await service.prepare(
            factory,
            llm=llm.load(),
            chat=chat.load(),
            secrets=secrets,
            registry=skills.load(),
            thread_id=chat_id,
            regenerate_message_id=body.message_id,
        )
    except (
        service.ChatInvalid,
        service.ChatUnavailable,
        threads.ChatNotFound,
        threads.MessageNotFound,
    ) as exc:
        raise _http(exc) from exc
    return _stream(factory, http, plan)


def _stream(factory: Any, http: Any, plan: service.Plan) -> StreamingResponse:
    return StreamingResponse(
        service.stream_plan(factory, http, plan),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/chats/{chat_id}/activate", response_model=ChatDetail)
async def activate(
    session: SessionDep, factory: SessionFactoryDep, chat_id: int, body: ChatActivate
) -> ChatDetail:
    try:
        await service.activate(factory, chat_id, body.message_id)
    except (threads.ChatNotFound, threads.MessageNotFound) as exc:
        raise _http(exc) from exc
    thread = await threads.get(session, chat_id)
    vacancy = await vacancies.find(session, thread.vacancy_id) if thread.vacancy_id else None
    data = await threads.detail(
        session,
        thread,
        vacancy.effective_title if vacancy else None,
        await _context_vacancy_title(session, thread),
    )
    return ChatDetail(**data)


@router.post("/chats/{chat_id}/messages/{message_id}/save-draft", response_model=DraftSaved)
async def save_draft(
    factory: SessionFactoryDep,
    skills: SkillStoreDep,
    chat_id: int,
    message_id: int,
) -> DraftSaved:
    try:
        draft, message = await service.save_draft(factory, chat_id, message_id, skills.load())
    except (
        service.ChatInvalid,
        service.ChatUnavailable,
        threads.ChatNotFound,
        threads.MessageNotFound,
    ) as exc:
        raise _http(exc) from exc
    return DraftSaved(
        draft=DraftOut(**draft) if draft is not None else None,
        message=message,
    )
