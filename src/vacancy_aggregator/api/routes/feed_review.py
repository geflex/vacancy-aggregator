"""The feed review API: start from the feed, poll, edit, apply (spec 052 §5)."""

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from vacancy_aggregator.api.deps import (
    ChatStoreDep,
    LlmStoreDep,
    PlaceStoreDep,
    ResumesDep,
    SecretStoreDep,
    SessionDep,
    SessionFactoryDep,
    SettingsDep,
    SkillStoreDep,
    SpecializationStoreDep,
)
from vacancy_aggregator.api.routes.vacancies._common import _delete_files, _ranked_filters
from vacancy_aggregator.api.schemas import (
    FeedReviewActionOut,
    FeedReviewApplyOut,
    FeedReviewApplyResult,
    FeedReviewContinue,
    FeedReviewIds,
    FeedReviewItemDetail,
    FeedReviewItemOut,
    FeedReviewPatch,
    FeedReviewRunOut,
    FeedReviewStart,
    FeedReviewStartOut,
)
from vacancy_aggregator.chat import threads
from vacancy_aggregator.chat.config import ChatCommand, FeedReviewSettings
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.models import (
    FeedReviewAction,
    FeedReviewItem,
    FeedReviewRun,
)
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.domain.groups import members
from vacancy_aggregator.feed_review import (
    actions,
    links,
    pipeline,
    service,
    snapshot,
    store,
)
from vacancy_aggregator.feed_review.target import manual as manual_target
from vacancy_aggregator.feed_review.target import target_data
from vacancy_aggregator.llm import prompt as letter_prompt
from vacancy_aggregator.llm.config import Preset
from vacancy_aggregator.llm.prompt import resume_text
from vacancy_aggregator.metadata import service as metadata_service
from vacancy_aggregator.tailor import service as tailor_service

router = APIRouter(tags=["feed-review"])


def _command(chat: Any) -> ChatCommand | None:
    config = chat.load()
    return next(
        (c for c in config.commands if c.kind == "feed_review" and c.enabled),
        None,
    )


def _prepared(command: ChatCommand, llm: Any, secrets: Any) -> service.Prepared:
    try:
        return service.prepare(command, llm.load(), secrets)
    except service.FeedReviewUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc


def _deps(skills: Any, specializations: Any, places: Any) -> actions.Deps:
    return actions.Deps(
        registry=skills.load(),
        specializations=specializations.load(),
        places=places.load(),
    )


def _action_out(row: FeedReviewAction) -> FeedReviewActionOut:
    return FeedReviewActionOut(
        id=row.id,
        kind=row.kind,
        payload=row.payload or {},
        before=row.before,
        status=row.status,
        auto=row.auto,
        error=row.error,
        applied_at=row.applied_at,
    )


def _item_out(item: FeedReviewItem, rows: list[FeedReviewAction]) -> FeedReviewItemOut:
    return FeedReviewItemOut(
        id=item.id,
        position_id=item.position_id,
        target_vacancy_id=item.target_vacancy_id,
        target_reason=item.target_reason,
        snapshot=item.snapshot or {},
        state=item.state,
        waiting_for=item.waiting_for,
        waiting_ref=item.waiting_ref,
        triage=item.triage,
        decision=item.decision,
        cv_variant_id=item.cv_variant_id,
        adaptation_id=item.adaptation_id,
        generation_id=item.generation_id,
        error=item.error,
        input_tokens=item.input_tokens,
        output_tokens=item.output_tokens,
        cached_input_tokens=item.cached_input_tokens,
        created_at=item.created_at,
        updated_at=item.updated_at,
        actions=[_action_out(a) for a in rows],
    )


def _item_detail(item: FeedReviewItem, rows: list[FeedReviewAction]) -> FeedReviewItemDetail:
    base = _item_out(item, rows)
    return FeedReviewItemDetail(
        **base.model_dump(),
        system_prompt=item.system_prompt,
        context=item.context,
    )


def _run_out(run: FeedReviewRun) -> FeedReviewRunOut:
    return FeedReviewRunOut(
        id=run.id,
        thread_id=run.thread_id,
        command_id=run.command_id,
        status=run.status,
        filters=run.filters or {},
        settings=run.settings or {},
        model=run.model or {},
        counts=run.counts or {},
        error=run.error,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cached_input_tokens=run.cached_input_tokens,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


async def _run(session: Any, run_id: int) -> FeedReviewRun:
    try:
        return await store.get_run(session, run_id)
    except store.RunNotFound as exc:
        raise HTTPException(404, "прогон не найден") from exc


async def _item(session: Any, run_id: int, item_id: int) -> FeedReviewItem:
    try:
        return await store.get_item(session, run_id, item_id)
    except store.ItemNotFound as exc:
        raise HTTPException(404, "пункт разбора не найден") from exc


def _title(settings: Any) -> str:
    now = datetime.now(UTC).astimezone(settings.zone)
    return f"Разбор ленты — {now:%d.%m, %H:%M}"


@router.post("/feed-reviews", response_model=FeedReviewStartOut, status_code=202)
async def start_review(
    session: SessionDep,
    settings: SettingsDep,
    chat: ChatStoreDep,
    llm: LlmStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
    factory: SessionFactoryDep,
    body: FeedReviewStart,
) -> FeedReviewStartOut:
    command = _command(chat)
    if command is None:
        raise HTTPException(
            409,
            "Команда разбора ленты не настроена: «Настройки → Чат → Разбор ленты».",
        )
    prepared = _prepared(command, llm, secrets)
    config = command.review or FeedReviewSettings()
    filters, _ = await _ranked_filters(session, settings, skills, body.filters)
    try:
        made = await snapshot.create(session, filters, config, sort=body.sort, order=body.order)
    except Exception as exc:
        raise HTTPException(422, f"Не удалось построить снимок ленты: {exc}") from exc
    if not made.items:
        raise HTTPException(409, "Разбирать нечего: подходящих вакансий нет.")
    thread = await threads.create(session, None)
    await threads.patch(session, thread, fields={"title": _title(settings)})
    run = FeedReviewRun(
        thread_id=thread.id,
        command_id=command.id,
        status="queued",
        filters=body.filters.model_dump(mode="json"),
        settings=config.model_dump(mode="json"),
        model={
            "provider": command.provider,
            "model": command.model,
            "params": command.params,
            "prompts": command.prompts,
        },
        counts={},
    )
    run = await store.add_run(session, run)
    await store.save_snapshot(session, run, made)
    counts = await store.refresh_counts(session, run)
    await threads.append(
        session,
        thread,
        parent_id=None,
        role="note",
        kind="feed_review",
        content="Разбор ленты",
        artifact={"feed_review_id": run.id},
        command_id=command.id,
    )
    await session.commit()
    pipeline.start(
        run.id,
        factory,
        prepared,
        limits=chat.load().limits,
        deps=_deps(skills, specializations, places),
        settings=config,
    )
    return FeedReviewStartOut(
        run=_run_out(run),
        thread_id=thread.id,
        counts=counts,
        limited=made.remaining,
        skipped_reviewed=made.skipped_reviewed,
        skipped_pending=made.skipped_pending,
    )


@router.get("/feed-reviews/{run_id}", response_model=FeedReviewRunOut)
async def get_run(session: SessionDep, run_id: int) -> FeedReviewRunOut:
    return _run_out(await _run(session, run_id))


@router.get("/feed-reviews/{run_id}/items", response_model=list[FeedReviewItemOut])
async def list_items(
    session: SessionDep,
    run_id: int,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> list[FeedReviewItemOut]:
    await _run(session, run_id)
    rows = await store.items(session, run_id)
    out = []
    for item in rows[offset : offset + limit]:
        out.append(_item_out(item, await store.actions(session, item.id)))
    return out


@router.get("/feed-reviews/{run_id}/items/{item_id}", response_model=FeedReviewItemDetail)
async def get_item(session: SessionDep, run_id: int, item_id: int) -> FeedReviewItemDetail:
    item = await _item(session, run_id, item_id)
    return _item_detail(item, await store.actions(session, item.id))


@router.patch("/feed-reviews/{run_id}/items/{item_id}", response_model=FeedReviewItemDetail)
async def patch_item(
    session: SessionDep,
    run_id: int,
    item_id: int,
    body: FeedReviewPatch,
) -> FeedReviewItemDetail:
    item = await _item(session, run_id, item_id)
    if item.state in ("applied", "skipped", "error"):
        raise HTTPException(409, "пункт уже завершён")
    fields = body.changed()
    if "target_vacancy_id" in fields:
        target = body.target_vacancy_id
        if target is None:
            raise HTTPException(422, "цель отклика не выбрана")
        group_members = await members(session, item.position_id)
        vacancy = next((v for v in group_members if v.id == target), None)
        if vacancy is None:
            raise HTTPException(422, "вакансия цели не входит в позицию")
        item.target_vacancy_id = target
        item.target_reason = "manual"
        source = await store.get_source(session, vacancy.source_id)
        data = dict(item.snapshot or {})
        contacts = data.get("contacts") or []
        found = manual_target(
            group_members,
            {vacancy.source_id: source} if source is not None else {},
            target,
        )
        data["target"] = target_data(found, contacts)
        item.snapshot = data
    if "cv_variant_id" in fields:
        item.cv_variant_id = body.cv_variant_id
    if "note" in fields:
        note = (body.note or "").strip()
        current = [
            action
            for action in await store.actions(session, item.id)
            if action.kind == "note" and action.status == "pending"
        ]
        if note:
            if current:
                for action in current:
                    action.payload = {**(action.payload or {}), "note": note}
            else:
                await actions.propose(session, item, "note", {"note": note})
        else:
            for action in current:
                action.status = "rejected"
    if "priority" in fields and body.priority is not None:
        await actions.propose(session, item, "priority", {"priority": body.priority})
    if "hide_reasons" in fields and body.hide_reasons:
        await actions.propose(
            session,
            item,
            "hide",
            {"hide_reasons": body.hide_reasons},
        )
    await store.flush(session)
    return _item_detail(item, await store.actions(session, item.id))


@router.post(
    "/feed-reviews/{run_id}/items/{item_id}/retry",
    response_model=FeedReviewItemDetail,
)
async def retry_item(
    session: SessionDep,
    run_id: int,
    item_id: int,
    chat: ChatStoreDep,
    llm: LlmStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
    factory: SessionFactoryDep,
) -> FeedReviewItemDetail:
    item = await _item(session, run_id, item_id)
    if item.state != "error":
        raise HTTPException(409, "повторить можно только пункт с ошибкой")
    command = _command(chat)
    if command is None:
        raise HTTPException(409, "Команда разбора ленты не настроена.")
    prepared = _prepared(command, llm, secrets)
    item.state, item.error = "new", None
    run = await _run(session, run_id)
    run.status = "running"
    await session.commit()
    pipeline.start(
        run.id,
        factory,
        prepared,
        limits=chat.load().limits,
        deps=_deps(skills, specializations, places),
        settings=FeedReviewSettings.model_validate(run.settings or {}),
    )
    return _item_detail(item, await store.actions(session, item.id))


@router.post(
    "/feed-reviews/{run_id}/items/{item_id}/metadata",
    response_model=FeedReviewItemDetail,
)
async def metadata_item(
    session: SessionDep,
    run_id: int,
    item_id: int,
    llm: LlmStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
) -> FeedReviewItemDetail:
    item = await _item(session, run_id, item_id)
    vacancy = (
        await store.get_vacancy(session, item.target_vacancy_id)
        if item.target_vacancy_id is not None
        else None
    )
    if vacancy is None:
        raise HTTPException(409, "у пункта нет цели отклика")
    try:
        prepared = metadata_service.prepare(llm.load(), secrets, None)
    except metadata_service.FillUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    try:
        result = await metadata_service.fill(
            vacancy,
            prepared,
            metadata_service.writer_for(prepared),
            skills=skills.load(),
            specializations=specializations.load(),
            places=places.load(),
        )
    except metadata_service.FillError as exc:
        raise HTTPException(502, str(exc)) from exc
    values = {field.field: field.after for field in result.fields}
    reasons = {field.field: field.reason for field in result.fields if field.reason}
    if values:
        item.decision = {**(item.decision or {}), "metadata_fields": list(values)}
        await store.flush(session)
        await actions.propose(session, item, "metadata", {"values": values, "reasons": reasons})
    await store.flush(session)
    return _item_detail(item, await store.actions(session, item.id))


@router.post("/feed-reviews/{run_id}/items/{item_id}/tailor", response_model=FeedReviewItemDetail)
async def tailor_item(
    session: SessionDep,
    run_id: int,
    item_id: int,
    llm: LlmStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
) -> FeedReviewItemDetail:
    item = await _item(session, run_id, item_id)
    run = await _run(session, run_id)
    if item.target_vacancy_id is None:
        raise HTTPException(409, "у пункта нет цели отклика")
    vacancy = await store.get_vacancy(session, item.target_vacancy_id)
    if vacancy is None:
        raise HTTPException(409, "цель отклика больше не существует")
    config = FeedReviewSettings.model_validate(run.settings or {})
    source = await store.get_source(session, vacancy.source_id)
    platform = source.platform if source is not None else None
    if links.is_hh(vacancy.url, platform) or platform in set(config.no_tailor_platforms):
        raise HTTPException(409, "для этой платформы адаптация недоступна")
    try:
        prepared = tailor_service.prepare(llm.load(), secrets, None)
    except tailor_service.TailorUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    variant = (
        await cv_domain.get_variant(session, item.cv_variant_id)
        if item.cv_variant_id is not None
        else None
    )
    if variant is None or variant.vacancy_id != vacancy.id:
        info = letter_prompt.VacancyInput(
            title=vacancy.effective_title,
            company=(vacancy.effective_metadata or {}).get("company"),
            description="",
        )
        name = f"{info.company} — {info.title}" if info.company else info.title
        variant = await cv_domain.create_variant(
            session, name, parent_id=None, vacancy_id=vacancy.id
        )
    try:
        adaptation = await tailor_service.generate(
            session,
            variant,
            skills.load(),
            prepared,
            tailor_service.writer_for(prepared),
        )
    except (tailor_service.TailorError, CvError) as exc:
        raise HTTPException(getattr(exc, "status", 409), str(exc)) from exc
    item.cv_variant_id = variant.id
    item.adaptation_id = adaptation.id
    item.state = "waiting"
    item.waiting_for = "adaptation_apply"
    item.waiting_ref = {"adaptation_id": adaptation.id}
    run.status = "awaiting_user"
    await store.flush(session)
    return _item_detail(item, await store.actions(session, item.id))


@router.post("/feed-reviews/{run_id}/items/{item_id}/letter", response_model=FeedReviewItemDetail)
async def letter_item(
    session: SessionDep,
    run_id: int,
    item_id: int,
    llm: LlmStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
) -> FeedReviewItemDetail:
    item = await _item(session, run_id, item_id)
    if item.target_vacancy_id is None:
        raise HTTPException(409, "у пункта нет цели отклика")
    vacancy = await store.get_vacancy(session, item.target_vacancy_id)
    if vacancy is None:
        raise HTTPException(409, "цель отклика больше не существует")
    llm_config = llm.load()
    preset_id = llm_config.default_preset
    preset = llm_config.preset(preset_id) if preset_id else None
    if preset is None:
        raise HTTPException(409, "Нет пресета сопроводительного: «Настройки → LLM».")
    provider = llm_config.provider(preset.provider)
    if provider is None:
        raise HTTPException(409, f"Нет провайдера {preset.provider!r}.")
    found = secrets.resolve(provider)
    if found is None:
        raise HTTPException(409, f"Не задан ключ API провайдера {provider.title}.")
    resume, language = await _resume_text(session, item, skills.load())
    lang: Literal["ru", "en"] = "ru" if language == "ru" else "en"
    system = _letter_prompt(preset)
    from vacancy_aggregator.llm.config import StepPreset

    letter_preset = StepPreset(
        id=preset.id,
        name=preset.name,
        provider=preset.provider,
        model=preset.model,
        params=preset.params,
    )
    user = letter_prompt.user_prompt(
        letter_prompt.VacancyInput(
            title=vacancy.effective_title,
            company=(vacancy.effective_metadata or {}).get("company"),
            description=vacancy.effective_description or "",
        ),
        resume,
        lang,
    )
    from langchain_core.messages import HumanMessage, SystemMessage

    from vacancy_aggregator.analyst.models import chat_model
    from vacancy_aggregator.domain import generations

    model = chat_model(provider, found[0], letter_preset)
    generation = await generations.start(
        session,
        vacancy_id=vacancy.id,
        cv_variant_id=item.cv_variant_id,
        resume_mode="variant" if item.cv_variant_id else "text",
        preset_id=preset.id,
        provider_id=provider.id,
        protocol=provider.protocol,
        model=preset.model,
        params={k: v for k, v in preset.params.items() if v is not None},
        system_prompt=system,
        user_prompt=user,
        lang=lang,
    )
    try:
        answer = await model.ainvoke([SystemMessage(content=system), HumanMessage(content=user)])
    except Exception as exc:
        await generations.finish(session, generation.id, output="", status="error", error=str(exc))
        raise HTTPException(502, f"Модель не ответила: {exc}") from exc
    text = str(getattr(answer, "text", "") or getattr(answer, "content", "")).strip()
    meta = getattr(answer, "usage_metadata", None) or {}
    await generations.finish(
        session,
        generation.id,
        output=text,
        status="done",
        input_tokens=int(meta.get("input_tokens") or 0) if isinstance(meta, dict) else None,
        output_tokens=int(meta.get("output_tokens") or 0) if isinstance(meta, dict) else None,
    )
    item.generation_id = generation.id
    await store.flush(session)
    return _item_detail(item, await store.actions(session, item.id))


def _letter_prompt(preset: Preset) -> str:
    from vacancy_aggregator.prompts import DEFAULT_PRESET_PROMPT, get_library

    return get_library().text(preset.prompt, DEFAULT_PRESET_PROMPT)


async def _resume_text(session: Any, item: FeedReviewItem, registry: Any) -> tuple[str, str]:
    if item.cv_variant_id is not None:
        variant = await cv_domain.get_variant(session, item.cv_variant_id)
        _, _, resolution = await cv_domain.resolve_variant(session, variant, registry)
        return resume_text(resolution.cv), resolution.cv.lang
    row = await cv_domain.get_profile(session)
    profile = cv_domain.parse_profile(row.document)
    resolution = resolve(profile, {}, registry, datetime.now(UTC).date(), show_projects=True)
    return resume_text(resolution.cv), resolution.cv.lang


@router.post(
    "/feed-reviews/{run_id}/items/{item_id}/continue",
    response_model=FeedReviewItemDetail,
)
async def continue_item(
    session: SessionDep,
    run_id: int,
    item_id: int,
    body: FeedReviewContinue,
) -> FeedReviewItemDetail:
    item = await _item(session, run_id, item_id)
    if item.state != "waiting":
        raise HTTPException(409, "пункт не ждёт продолжения")
    item.waiting_for = item.waiting_ref = None
    item.state = "decided"
    await store.flush(session)
    await actions.maybe_mark(session, item)
    return _item_detail(item, await store.actions(session, item.id))


@router.post("/feed-reviews/{run_id}/items/{item_id}/skip", response_model=FeedReviewItemDetail)
async def skip_item(session: SessionDep, run_id: int, item_id: int) -> FeedReviewItemDetail:
    item = await _item(session, run_id, item_id)
    item.state, item.waiting_for, item.waiting_ref = "skipped", None, None
    await store.flush(session)
    await actions.maybe_mark(session, item)
    return _item_detail(item, await store.actions(session, item.id))


@router.post(
    "/feed-reviews/{run_id}/actions/{action_id}/undo",
    response_model=FeedReviewItemDetail,
)
async def undo_action(
    session: SessionDep,
    run_id: int,
    action_id: int,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
) -> FeedReviewItemDetail:
    action = await store.get_action(session, run_id, action_id)
    if action is None:
        raise HTTPException(404, "действие не найдено")
    result = await actions.undo(session, action, _deps(skills, specializations, places))
    if result.status == "stale":
        raise HTTPException(409, result.error or "действие устарело")
    item = await store.get_item(session, run_id, action.item_id)
    return _item_detail(item, await store.actions(session, item.id))


@router.post("/feed-reviews/{run_id}/apply", response_model=FeedReviewApplyOut)
async def apply_actions(
    session: SessionDep,
    run_id: int,
    body: FeedReviewIds,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
    resumes: ResumesDep,
    tasks: BackgroundTasks,
) -> FeedReviewApplyOut:
    run = await _run(session, run_id)
    results = await actions.apply_batch(
        session, run, body.action_ids, _deps(skills, specializations, places)
    )
    paths = [path for result in results for path in result.paths]
    if paths:
        tasks.add_task(_delete_files, resumes, paths)
    await store.refresh_counts(session, run)
    if not (run.counts or {}).get("pending") and run.status == "awaiting_user":
        run.status = "done"
    await store.flush(session)
    return FeedReviewApplyOut(
        results=[
            FeedReviewApplyResult(action_id=r.action_id, status=r.status, error=r.error)
            for r in results
        ]
    )


@router.post("/feed-reviews/{run_id}/reject", response_model=FeedReviewApplyOut)
async def reject_actions(
    session: SessionDep, run_id: int, body: FeedReviewIds
) -> FeedReviewApplyOut:
    run = await _run(session, run_id)
    await actions.reject(session, run, body.action_ids)
    await store.refresh_counts(session, run)
    if not (run.counts or {}).get("pending") and run.status == "awaiting_user":
        run.status = "done"
    await store.flush(session)
    return FeedReviewApplyOut(
        results=[
            FeedReviewApplyResult(action_id=action_id, status="rejected")
            for action_id in body.action_ids
        ]
    )


@router.post("/feed-reviews/{run_id}/finish", response_model=FeedReviewRunOut)
async def finish_review(session: SessionDep, run_id: int) -> FeedReviewRunOut:
    run = await _run(session, run_id)
    await actions.finish(session, run)
    await store.refresh_counts(session, run)
    await store.status(session, run, "done")
    return _run_out(run)


@router.post("/feed-reviews/{run_id}/stop", response_model=FeedReviewRunOut)
async def stop_review(session: SessionDep, run_id: int) -> FeedReviewRunOut:
    run = await _run(session, run_id)
    await pipeline.stop(run_id)
    await store.refresh_counts(session, run)
    await store.status(session, run, "stopped")
    return _run_out(run)


@router.post("/feed-reviews/{run_id}/resume", response_model=FeedReviewRunOut)
async def resume_review(
    session: SessionDep,
    run_id: int,
    chat: ChatStoreDep,
    llm: LlmStoreDep,
    secrets: SecretStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
    factory: SessionFactoryDep,
) -> FeedReviewRunOut:
    run = await _run(session, run_id)
    command = _command(chat)
    if command is None:
        raise HTTPException(409, "Команда разбора ленты не настроена.")
    prepared = _prepared(command, llm, secrets)
    config = FeedReviewSettings.model_validate(run.settings or {})
    await store.status(session, run, "running")
    await session.commit()
    pipeline.start(
        run.id,
        factory,
        prepared,
        limits=chat.load().limits,
        deps=_deps(skills, specializations, places),
        settings=config,
    )
    return _run_out(run)
