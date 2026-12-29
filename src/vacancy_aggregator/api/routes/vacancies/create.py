"""Vacancies created by hand and added by a link (spec 001 §5.5, 023)."""

import uuid
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from vacancy_aggregator.api.deps import (
    Session,
    SessionDep,
    SettingsDep,
)
from vacancy_aggregator.api.routes.vacancies.card import _detail, _get
from vacancy_aggregator.api.schemas import (
    ByLinkRequest,
    ByLinkResult,
    LinkCheck,
    LinkSource,
    RunOut,
    VacancyCreate,
    VacancyDetail,
)
from vacancy_aggregator.config.models import Settings
from vacancy_aggregator.domain import manual_sources
from vacancy_aggregator.domain.same_page import find_existing
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.fields import (
    OVERRIDABLE_COLUMNS,
    InvalidFieldValue,
    is_valid_field_name,
    validate_value,
)
from vacancy_aggregator.runs.by_link import (
    NOT_RECOGNIZED,
    LinkRef,
    enqueue_add,
    resolve_link,
    settings_sources,
)
from vacancy_aggregator.vacancy import NormalizedVacancy

router = APIRouter(tags=["vacancies"])


@router.post("/vacancies", response_model=VacancyDetail, status_code=201)
async def create_vacancy(
    session: SessionDep, settings: SettingsDep, body: VacancyCreate
) -> VacancyDetail:
    await manual_sources.check_destination(session, settings, body.source_id)
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "title: expected non-empty string")
    try:
        metadata = {}
        for name, value in body.metadata.items():
            if not is_valid_field_name(name) or name in OVERRIDABLE_COLUMNS:
                raise InvalidFieldValue(f"invalid field name {name!r}")
            metadata[name] = validate_value(name, value)
    except InvalidFieldValue as exc:
        raise HTTPException(422, str(exc)) from exc
    text = body.description_text or ""
    item = NormalizedVacancy(
        external_id=str(uuid.uuid4()),
        title=title,
        url=body.url or None,
        description_text=text or None,
        published_at=body.published_at or datetime.now(UTC),
        metadata=metadata,
    )
    # Like collected vacancies: the extractor fills fields left empty (spec §3.5).
    result = await upsert_vacancy(
        session,
        body.source_id,
        item,
        extract_metadata(f"{title}\n{text}"),
        dedup=settings.dedup,
        creation_method="manual",
    )
    return await _detail(session, await _get(session, result.vacancy_id))


async def _check_link(
    session: Session, settings: Settings, url: str
) -> tuple[LinkCheck, LinkRef | None]:
    try:
        ref = await resolve_link(url)
    except httpx.HTTPError as exc:
        error = f"не удалось раскрыть ссылку ({exc or type(exc).__name__})"
        return LinkCheck(platform=None, error=error), None
    if ref is None:
        return LinkCheck(platform=None), None
    chat = None
    if ref.post is not None:
        username, chat_id = ref.post.chat.username, ref.post.chat.chat_id
        chat = f"@{username}" if username else f"c/{chat_id}"
    check = LinkCheck(
        platform=ref.platform,
        url=ref.url,
        chat=chat,
        sources=[LinkSource(id=s.id, name=s.name or s.id) for s in settings_sources(settings, ref)],
        existing=await find_existing(session, ref.key),
    )
    return check, ref


@router.get("/vacancies/by-link/check", response_model=LinkCheck)
async def check_link(session: SessionDep, settings: SettingsDep, url: str) -> LinkCheck:
    """What a pasted link points to (spec 023 §6): shown under the field before loading."""
    return (await _check_link(session, settings, url))[0]


@router.post("/vacancies/by-link", response_model=ByLinkResult)
async def add_by_link(
    session: SessionDep, settings: SettingsDep, body: ByLinkRequest
) -> ByLinkResult:
    """Queue loading the vacancy of a link (spec 023); poll `/runs/{id}` for its `vacancy_id`.
    A page already stored is not loaded again: its vacancy is returned instead (§3)."""
    check, ref = await _check_link(session, settings, body.url)
    if ref is None:
        raise HTTPException(422, check.error or NOT_RECOGNIZED)
    if check.existing is not None:
        return ByLinkResult(existing=check.existing)
    if body.settings_source is not None and body.settings_source not in {
        s.id for s in check.sources
    }:
        raise HTTPException(422, f"источник {body.settings_source!r} не подходит для этой ссылки")
    run = await enqueue_add(session, ref.url, body.settings_source)
    return ByLinkResult(run=RunOut.model_validate(run))


class Destination(BaseModel):
    source_id: str


@router.patch("/vacancies/{vacancy_id}/source")
async def move_vacancy(
    session: SessionDep, settings: SettingsDep, vacancy_id: int, body: Destination
) -> VacancyDetail:
    vacancy = await manual_sources.move_vacancy(session, settings, vacancy_id, body.source_id)
    return await _detail(session, vacancy)
