"""Feeds, vacancy cards, overrides, similar vacancies, groups, deletion (spec §5.3–§8)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
import nh3
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from sqlalchemy import CompoundSelect, Select, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.api.deps import ResumesDep, SessionDep, SettingsDep, SkillStoreDep
from vacancy_aggregator.api.routes.applications import application_out
from vacancy_aggregator.api.schemas import (
    BulkDeleteRequest,
    BulkHideRequest,
    ByLinkRequest,
    ByLinkResult,
    CompanyApplication,
    CountResult,
    CvDocumentMatch,
    CvMatchesOut,
    CvSnapshotMatch,
    CvVariantMatch,
    CvVariantRef,
    DedupPreview,
    DedupStatus,
    FeedPage,
    FeedPageQuery,
    FeedQuery,
    GroupMember,
    LinkCheck,
    LinkRequest,
    LinkSource,
    MetadataPatch,
    RunOut,
    SimilarItem,
    VacancyCreate,
    VacancyDetail,
    VacancyItem,
    VacancyPatch,
)
from vacancy_aggregator.companies import registry
from vacancy_aggregator.config.models import MANUAL_SOURCE_ID, Settings
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.connectors.htmltext import absolute_href
from vacancy_aggregator.connectors.registry import platform_of
from vacancy_aggregator.cv.match import Experience, Match, match
from vacancy_aggregator.db.models import (
    Application,
    CompanyName,
    CvSnapshot,
    CvVariant,
    FeedView,
    Run,
    Source,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain import autolink, groups, position_sync, stats
from vacancy_aggregator.domain.applications import ResumeStore
from vacancy_aggregator.domain.cv import cv_matches, position_skills, ranking_experience
from vacancy_aggregator.domain.cv_library import release
from vacancy_aggregator.domain.deletion import delete_vacancies, released_by
from vacancy_aggregator.domain.feed import (
    FeedFilters,
    base_select,
    decode_cursor,
    encode_cursor,
    match_select,
    next_cursor,
    paged_select,
    ranked_ids,
)
from vacancy_aggregator.domain.fields import (
    OVERRIDABLE_COLUMNS,
    InvalidFieldValue,
    is_valid_field_name,
    validate_value,
)
from vacancy_aggregator.domain.same_page import find_existing
from vacancy_aggregator.domain.vacancies import apply_place, upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.matching.query import QuerySyntaxError
from vacancy_aggregator.runs.by_link import (
    NOT_RECOGNIZED,
    LinkRef,
    enqueue_add,
    refresh_link,
    resolve_link,
    settings_sources,
)
from vacancy_aggregator.runs.refresh import RefreshError, enqueue_refresh
from vacancy_aggregator.similarity.search import (
    find_similar,
    index_vacancy,
    stale_condition,
    store_similar,
)
from vacancy_aggregator.skills import SkillStore
from vacancy_aggregator.skills.registry import Registry

router = APIRouter(tags=["vacancies"])

SNIPPET_LEN = 300


def _attribute_filter(tag: str, attr: str, value: str) -> str | None:
    """A link without a scheme gets one, or is dropped (spec 001 §8.3, B71)."""
    return absolute_href(value) if tag == "a" and attr == "href" else value


def sanitize_html(html: str | None) -> str | None:
    if not html:
        return None
    return nh3.clean(
        html,
        attribute_filter=_attribute_filter,
        link_rel="noopener noreferrer nofollow",
        set_tag_attribute_values={"a": {"target": "_blank"}},
    )


def _as_text(value: Any) -> str | None:
    return str(value).strip() or None if value is not None else None


def _as_list(value: Any) -> list[str]:
    """A list field as strings: a scalar is a list of one, empty values are dropped."""
    values = value if isinstance(value, list) else [value]
    return [str(v) for v in values if v not in (None, "")]


def _application_out(row: registry.ApplicationRow) -> CompanyApplication:
    return CompanyApplication(
        vacancy_id=row.vacancy_id,
        title=row.title,
        applied_at=row.applied_at,
        stage=row.stage,
        outcome=row.outcome,
    )


async def company_fields(
    session: AsyncSession, entries: list[tuple[Any, int]]
) -> tuple[list[dict[str, Any]], dict[int, list[registry.ApplicationRow]]]:
    """Company fields of `(raw company, group id)` entries (spec 021 §4.3): applications to
    the company count without the entry's own position's. Also applications by company."""
    refs = await registry.refs_of(session, [raw for raw, _ in entries])
    by_company: dict[int, list[registry.ApplicationRow]] = {}
    for row in await registry.applications_of(session, {r.id for r in refs.values()}):
        by_company.setdefault(row.company_id, []).append(row)
    fields = []
    for raw, group_id in entries:
        text = _as_text(raw) if isinstance(raw, str) else None
        ref = refs.get(raw) if text else None
        others = [a for a in by_company.get(ref.id, []) if a.group_id != group_id] if ref else []
        fields.append(
            {
                "company": ref.name if ref else text,
                "company_id": ref.id if ref else None,
                "company_raw": text,
                "company_notes": ref.notes if ref else "",
                "company_applications": len(others),
                "company_last_application": _application_out(others[0]) if others else None,
            }
        )
    return fields, by_company


async def _sources(session: AsyncSession) -> dict[str, Source]:
    return {s.id: s for s in await session.scalars(select(Source))}


async def _items(
    session: AsyncSession,
    vacancies: list[Vacancy],
    *,
    feed_key: str | None = None,
    ranks: dict[int, float] | None = None,
    matches: dict[int, Match | None] | None = None,
) -> list[VacancyItem]:
    sources = await _sources(session)
    group_ids = {v.group_id for v in vacancies}
    sizes = await groups.group_sizes(session, group_ids)
    positions = {
        g.id: g
        for g in await session.scalars(select(VacancyGroup).where(VacancyGroup.id.in_(group_ids)))
    }
    # A position's application is shown on all its vacancies (spec 002 §3 p.8).
    by_group: dict[int, Application] = {}
    for a, group_id in (
        await session.execute(
            select(Application, Vacancy.group_id)
            .join(Vacancy, Vacancy.id == Application.vacancy_id)
            .where(Vacancy.group_id.in_(group_ids))
            .order_by(Application.applied_at.desc(), Application.id.desc())
        )
    ).all():  # the earliest one of a group wins, like in domain.applications.get_application
        by_group[group_id] = a
    pending_groups = set(
        await session.scalars(
            select(Vacancy.group_id).where(Vacancy.group_id.in_(group_ids), Vacancy.link_pending)
        )
    )
    seen_at = None
    if feed_key is not None:
        seen_at = await session.scalar(
            select(FeedView.last_viewed_at).where(FeedView.feed_key == feed_key)
        )
    companies, _ = await company_fields(
        session, [(positions[v.group_id].merged.get("company"), v.group_id) for v in vacancies]
    )
    items = []
    for v, company in zip(vacancies, companies, strict=True):
        source = sources[v.source_id]
        description = v.effective_description or ""
        application = by_group.get(v.group_id)
        position = positions[v.group_id]
        items.append(
            VacancyItem(
                id=v.id,
                source_id=v.source_id,
                source_name=source.name,
                platform=source.platform,
                title=v.effective_title,
                url=v.url,
                published_at=v.published_at,
                first_seen_at=v.first_seen_at,
                snippet=description[:SNIPPET_LEN] + ("…" if len(description) > SNIPPET_LEN else ""),
                metadata=position.merged,  # the position's values (spec 006 §3.4)
                group_id=v.group_id,
                group_size=sizes.get(v.group_id, 1),
                group_conflicts=len(position.conflicts or []),
                is_canonical=position.canonical_vacancy_id == v.id,
                is_new=feed_key is not None and (seen_at is None or v.first_seen_at > seen_at),
                hidden=position.hidden,
                is_archived=v.is_archived,
                has_overrides=bool(v.manual_metadata),
                rank=(ranks or {}).get(v.id),
                match=(matches or {}).get(v.id),
                priority=position.priority,
                notes=position.notes,
                stage=application.stage if application else None,
                outcome=application.outcome if application else None,
                other_application=application is not None and application.vacancy_id != v.id,
                link_pending=v.link_pending,
                link_score=v.link_score,
                group_pending=v.group_id in pending_groups,
                followed_platform=platform_of(v.followed_url),
                **company,
            )
        )
    return items


def _delete_files(resumes: ResumeStore, paths: list[str]) -> None:
    for path in paths:
        resumes.delete(path)


async def _filters(session: AsyncSession, settings: Settings, query: FeedQuery) -> FeedFilters:
    filters = query.to_filters()
    if query.expired_on is not None:  # spec 014 §5.2
        day = query.expired_on
        expired = await stats.expired_positions(session, settings, day, day)
        filters.group_ids = sorted(expired.get(day, ()))
    return filters


def _in_match_range(score: int | None, query: FeedQuery) -> bool:
    """Spec 011 §6.7: «не задано» — only without a score, a range — only scored, bounds included."""
    if "match" in query.missing:
        return score is None
    if score is None:
        return False
    low, high = query.match_min, query.match_max
    return (low is None or score >= low) and (high is None or score <= high)


async def _ranked_filters(
    session: AsyncSession, settings: Settings, store: SkillStore, query: FeedQuery
) -> tuple[FeedFilters, Registry, Experience]:
    """The filters with the skill match resolved to vacancies, shared by everything the feed's
    filters drive. An empty profile has no scores, so the range is not applied (spec 011 §6.7)."""
    filters = await _filters(session, settings, query)
    registry = store.load()
    mine = await ranking_experience(session, registry, query.rank_by, query.rank_document)
    if query.filters_by_match and mine:
        try:
            rows = (await session.execute(match_select(filters))).all()
        except QuerySyntaxError as exc:
            raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
        scored = ((r.id, match(r.skills, mine, registry)) for r in rows)
        filters.vacancy_ids = [
            i for i, m in scored if _in_match_range(m.score if m else None, query)
        ]
    return filters, registry, mine


def _feed_key(source_id: str | None) -> str:
    return f"source:{source_id}" if source_id else "all"


@router.get("/vacancies", response_model=FeedPage)
async def feed(
    session: SessionDep,
    store: SkillStoreDep,
    settings: SettingsDep,
    query: Annotated[FeedPageQuery, Query()],
) -> FeedPage:
    filters, registry, mine = await _ranked_filters(session, settings, store, query)
    sort = query.sort
    if sort == "match" and not mine:  # an empty profile: nothing to rank by (spec 011 §6.3)
        sort = "published"
    if sort == "match":
        return await _match_page(session, filters, query, mine, registry)
    try:
        stmt, sort = paged_select(
            filters, sort, query.cursor, query.limit, ascending=query.order == "asc"
        )
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    rows = (await session.execute(stmt)).all()
    page = rows[: query.limit]
    total = None
    if query.cursor is None:
        total = await session.scalar(base_select(filters, func.count(Vacancy.id)))
    vacancies = [r.Vacancy for r in page]
    items = await _items(
        session,
        vacancies,
        feed_key=_feed_key(query.source_id),
        ranks={r.Vacancy.id: float(r.rank) for r in page} if sort == "relevance" else None,
        matches=await _matches(session, vacancies, mine, registry),
    )
    return FeedPage(
        items=items, next_cursor=next_cursor(rows, sort, query.cursor, query.limit), total=total
    )


async def _matches(
    session: AsyncSession, vacancies: list[Vacancy], mine: Experience, registry: Registry
) -> dict[int, Match | None]:
    """The score of each vacancy by its position's skills (spec 011 §6.2)."""
    if not mine or not vacancies:
        return {}
    group_ids = {v.group_id for v in vacancies}
    merged: dict[int, dict[str, Any]] = dict(
        (
            await session.execute(
                select(VacancyGroup.id, VacancyGroup.merged).where(VacancyGroup.id.in_(group_ids))
            )
        ).all()
    )
    return {
        v.id: match((merged.get(v.group_id) or {}).get("skills"), mine, registry) for v in vacancies
    }


async def _match_page(
    session: AsyncSession,
    filters: FeedFilters,
    query: FeedPageQuery,
    mine: Experience,
    registry: Registry,
) -> FeedPage:
    """Sorted by the score: every filtered vacancy is scored, the page is an offset into them."""
    try:
        rows = (await session.execute(match_select(filters))).all()
        pos = decode_cursor(query.cursor)
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    matches = {r.id: match(r.skills, mine, registry) for r in rows}
    scores = {k: m.score if m else None for k, m in matches.items()}
    ids = ranked_ids(rows, scores, ascending=query.order == "asc")
    offset = int(pos["o"]) if pos else 0
    page_ids = ids[offset : offset + query.limit]
    by_id = {
        v.id: v for v in await session.scalars(select(Vacancy).where(Vacancy.id.in_(page_ids)))
    }
    items = await _items(
        session,
        [by_id[i] for i in page_ids],
        feed_key=_feed_key(query.source_id),
        matches={i: matches[i] for i in page_ids},
    )
    more = offset + query.limit < len(ids)
    return FeedPage(
        items=items,
        next_cursor=encode_cursor({"o": offset + query.limit}) if more else None,
        total=len(rows) if query.cursor is None else None,
    )


@router.post("/feeds/{feed_key}/seen", status_code=204)
async def mark_seen(session: SessionDep, feed_key: str) -> None:
    now = datetime.now(UTC)
    stmt = insert(FeedView).values(feed_key=feed_key, last_viewed_at=now)
    await session.execute(
        stmt.on_conflict_do_update(index_elements=[FeedView.feed_key], set_={"last_viewed_at": now})
    )


async def _get(session: AsyncSession, vacancy_id: int) -> Vacancy:
    vacancy = await session.get(Vacancy, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, "vacancy not found")
    return vacancy


async def _detail(session: AsyncSession, vacancy: Vacancy) -> VacancyDetail:
    await session.refresh(vacancy)
    (item,) = await _items(session, [vacancy])
    members: list[GroupMember] = []
    group = await session.get_one(VacancyGroup, vacancy.group_id)
    if item.group_size > 1:
        sources = await _sources(session)
        for m in await groups.members(session, vacancy.group_id):
            members.append(
                GroupMember(
                    id=m.id,
                    source_id=m.source_id,
                    source_name=sources[m.source_id].name,
                    title=m.effective_title,
                    url=m.url,
                    published_at=m.published_at,
                    company=_as_text(m.effective_metadata.get("company")),
                    location=_as_list(m.effective_metadata.get("location")),
                    place=_as_list(m.effective_metadata.get("place")),
                    hidden=group.hidden,
                    is_canonical=m.id == group.canonical_vacancy_id,
                    link_pending=m.link_pending,
                    link_score=m.link_score,
                )
            )
    # The card's company is the vacancy's own (spec 021 §4.3), like its metadata (006 §3.4).
    (company,), by_company = await company_fields(
        session, [(vacancy.effective_metadata.get("company"), vacancy.group_id)]
    )
    company_names = []
    if company["company_id"] is not None:
        company_names = list(
            await session.scalars(
                select(CompanyName.name)
                .where(CompanyName.company_id == company["company_id"])
                .order_by(CompanyName.id)
            )
        )
    manual_html = "description_text" in vacancy.manual_metadata
    # The card shows and edits the vacancy's own values; the position's — next to them (006 §3.4).
    return VacancyDetail(
        **(item.model_dump() | {"metadata": vacancy.effective_metadata} | company),
        position_metadata=group.merged,
        company_names=company_names,
        company_applications_list=[
            _application_out(a)
            for a in by_company.get(company["company_id"] or 0, [])
            if a.group_id != vacancy.group_id
        ],
        description_html=None if manual_html else sanitize_html(vacancy.description_html),
        description_text=vacancy.effective_description,
        source_metadata=vacancy.source_metadata,
        manual_metadata=vacancy.manual_metadata,
        metadata_origin=vacancy.metadata_origin,
        platform_title=vacancy.title,
        added_by_link=refresh_link(vacancy) is not None,
        platform_description_html=sanitize_html(vacancy.description_html) if manual_html else None,
        platform_description_text=vacancy.description_text if manual_html else None,
        group=members,
        application=await application_out(session, vacancy.id),
        cv_variants=[
            CvVariantRef(id=v.id, name=v.name)
            for v in await session.scalars(
                select(CvVariant).where(CvVariant.vacancy_id == vacancy.id).order_by(CvVariant.id)
            )
        ],
        followed_url=vacancy.followed_url,
        post_text=(vacancy.raw or {}).get("post", {}).get("description_text")
        if vacancy.followed_url
        else None,
    )


@router.get("/vacancies/{vacancy_id}", response_model=VacancyDetail)
async def get_vacancy(session: SessionDep, vacancy_id: int) -> VacancyDetail:
    return await _detail(session, await _get(session, vacancy_id))


@router.get("/vacancies/{vacancy_id}/cv-matches", response_model=CvMatchesOut)
async def get_cv_matches(
    session: SessionDep, store: SkillStoreDep, vacancy_id: int
) -> CvMatchesOut:
    """How the profile and each resume variant match the vacancy (spec 011 §6.6)."""
    vacancy = await _get(session, vacancy_id)
    registry = store.load()
    skills = await position_skills(session, vacancy)
    found = await cv_matches(session, registry, skills)
    snapshots = await session.execute(select(CvSnapshot.id, CvSnapshot.experience))
    return CvMatchesOut(
        profile=found.profile,
        variants=[CvVariantMatch(variant_id=k, match=m) for k, m in found.variants.items()],
        snapshots=[
            CvSnapshotMatch(
                snapshot_id=sid, match=match(skills, experience, registry) if experience else None
            )
            for sid, experience in snapshots
        ],
        documents=[CvDocumentMatch(document_id=k, match=m) for k, m in found.documents.items()],
    )


@router.patch("/vacancies/{vacancy_id}/metadata", response_model=VacancyDetail)
async def patch_metadata(
    session: SessionDep, settings: SettingsDep, vacancy_id: int, body: MetadataPatch
) -> VacancyDetail:
    vacancy = await _get(session, vacancy_id)
    manual: dict[str, Any] = dict(vacancy.manual_metadata)
    try:
        for name, value in body.set.items():
            if not is_valid_field_name(name):
                raise InvalidFieldValue(f"invalid field name {name!r}")
            if value is None and name in OVERRIDABLE_COLUMNS:
                raise InvalidFieldValue(f"{name} cannot be cleared, reset it instead")
            manual[name] = validate_value(name, value)
    except InvalidFieldValue as exc:
        raise HTTPException(422, str(exc)) from exc
    for name in body.reset:
        manual.pop(name, None)
    vacancy.manual_metadata = manual  # reassign: JSONB changes are not tracked in place
    if "location" in [*body.set, *body.reset]:  # the derived place follows it (spec 022 §3.3)
        metadata, origin = dict(vacancy.source_metadata), dict(vacancy.metadata_origin)
        apply_place(metadata, origin, manual)
        vacancy.source_metadata, vacancy.metadata_origin = metadata, origin
    position_sync.touch(session, vacancy)
    await position_sync.apply(session)
    if any(name in OVERRIDABLE_COLUMNS for name in [*body.set, *body.reset]):
        await index_vacancy(session, vacancy.id)
        await store_similar(session, vacancy.id, settings.dedup)
    return await _detail(session, vacancy)


@router.delete("/vacancies/{vacancy_id}/metadata/{field}", response_model=VacancyDetail)
async def reset_field(
    session: SessionDep, settings: SettingsDep, vacancy_id: int, field: str
) -> VacancyDetail:
    return await patch_metadata(session, settings, vacancy_id, MetadataPatch(reset=[field]))


@router.post("/vacancies", response_model=VacancyDetail, status_code=201)
async def create_vacancy(
    session: SessionDep, settings: SettingsDep, body: VacancyCreate
) -> VacancyDetail:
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
        MANUAL_SOURCE_ID,
        item,
        extract_metadata(f"{title}\n{text}"),
        dedup=settings.dedup,
    )
    return await _detail(session, await _get(session, result.vacancy_id))


async def _check_link(
    session: AsyncSession, settings: Settings, url: str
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


@router.patch("/vacancies/{vacancy_id}", response_model=VacancyDetail)
async def patch_vacancy(session: SessionDep, vacancy_id: int, body: VacancyPatch) -> VacancyDetail:
    vacancy = await _get(session, vacancy_id)
    values: dict[str, Any] = {}
    if body.hidden is not None:
        values["hidden"] = body.hidden
    if "priority" in body.model_fields_set:
        values["priority"] = body.priority
    if body.notes is not None:
        values["notes"] = body.notes
    await groups.share(session, vacancy, **values)  # the whole group (spec 002 §3 p.8)
    return await _detail(session, vacancy)


@router.delete("/vacancies/{vacancy_id}", status_code=204)
async def delete_vacancy(
    session: SessionDep,
    resumes: ResumesDep,
    tasks: BackgroundTasks,
    vacancy_id: int,
    exclude: bool = True,
) -> None:
    """`exclude=false`: no exclusion record, the vacancy may be collected again (spec §5.4)."""
    await _get(session, vacancy_id)
    released = await released_by(session, [vacancy_id])
    await delete_vacancies(session, [vacancy_id], exclude=exclude)
    paths = await release(session, released)
    tasks.add_task(_delete_files, resumes, paths)  # after the transaction is committed


@router.post("/vacancies/delete", response_model=CountResult)
async def bulk_delete(
    session: SessionDep,
    settings: SettingsDep,
    store: SkillStoreDep,
    resumes: ResumesDep,
    tasks: BackgroundTasks,
    body: BulkDeleteRequest,
) -> CountResult:
    """Delete everything matching the filters; `dry_run` only counts (for the confirmation)."""
    filters, _, _ = await _ranked_filters(session, settings, store, body.filters)
    try:
        matched = base_select(filters, Vacancy.id)
        query: Select[Any] | CompoundSelect[Any] = matched
        if body.whole_groups and filters.deduplicated:
            in_groups = select(Vacancy.id).where(
                Vacancy.group_id.in_(base_select(filters, Vacancy.group_id).scalar_subquery())
            )
            query = matched.union(in_groups)
        ids = list(await session.scalars(query))
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    released = await released_by(session, ids)
    if body.dry_run:
        return CountResult(count=len(ids), applications=released.count)
    count = await delete_vacancies(session, ids, exclude=body.exclude)
    tasks.add_task(_delete_files, resumes, await release(session, released))
    return CountResult(count=count, applications=released.count)


@router.post("/vacancies/hide", response_model=CountResult)
async def bulk_hide(
    session: SessionDep, settings: SettingsDep, store: SkillStoreDep, body: BulkHideRequest
) -> CountResult:
    """Hide the positions of everything matching the filters (spec §8.3); `dry_run` only counts.

    Hiding belongs to the position, so a whole group is hidden; hidden ones are left as they are.
    """
    filters, _, _ = await _ranked_filters(session, settings, store, body.filters)
    try:
        matched = base_select(filters, VacancyGroup.id).where(VacancyGroup.hidden.is_(False))
        group_ids = list(await session.scalars(matched.distinct()))
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    if not body.dry_run and group_ids:
        for group in await session.scalars(
            select(VacancyGroup).where(VacancyGroup.id.in_(group_ids))
        ):
            groups.set_hidden(group, True)
        await session.flush()
    return CountResult(count=len(group_ids))


@router.post("/vacancies/{vacancy_id}/refresh", response_model=RunOut, status_code=202)
async def refresh(session: SessionDep, settings: SettingsDep, vacancy_id: int) -> Run:
    """Queue a refresh of this vacancy from its platform (spec §8.3); poll `/runs/{id}`."""
    vacancy = await _get(session, vacancy_id)
    if vacancy.source_id == MANUAL_SOURCE_ID and refresh_link(vacancy) is None:
        raise HTTPException(409, "вакансия создана вручную — обновлять её неоткуда")
    try:
        return await enqueue_refresh(session, vacancy, settings)
    except RefreshError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/vacancies/{vacancy_id}/similar", response_model=list[SimilarItem])
async def similar(
    session: SessionDep,
    settings: SettingsDep,
    vacancy_id: int,
    threshold: Annotated[float | None, Query(ge=0, le=1)] = None,
    limit: Annotated[int | None, Query(ge=1, le=200)] = None,
) -> list[SimilarItem]:
    await _get(session, vacancy_id)
    found = await find_similar(
        session,
        vacancy_id,
        threshold=settings.dedup.similarity_threshold if threshold is None else threshold,
        limit=limit or settings.dedup.max_candidates,
        dedup=settings.dedup,
    )
    by_id = {
        v.id: v
        for v in await session.scalars(
            select(Vacancy).where(Vacancy.id.in_([s.vacancy_id for s in found]))
        )
    }
    items = {i.id: i for i in await _items(session, list(by_id.values()))}
    return [SimilarItem(vacancy=items[s.vacancy_id], similarity=s.similarity) for s in found]


@router.post("/vacancies/{vacancy_id}/links", response_model=VacancyDetail)
async def link(session: SessionDep, vacancy_id: int, body: LinkRequest) -> VacancyDetail:
    try:
        await groups.link(session, vacancy_id, body.other_id)
    except groups.GroupConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except groups.GroupError as exc:
        raise HTTPException(422, str(exc)) from exc
    return await _detail(session, await _get(session, vacancy_id))


@router.delete("/vacancies/{vacancy_id}/group", response_model=VacancyDetail)
async def unlink(session: SessionDep, vacancy_id: int, keep_values: bool = False) -> VacancyDetail:
    """`keep_values`: the position's resolved values become the vacancy's overrides (006 §2.1)."""
    try:
        await groups.unlink(session, vacancy_id, keep_values=keep_values)
    except groups.GroupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return await _detail(session, await _get(session, vacancy_id))


@router.post("/vacancies/{vacancy_id}/link/confirm", response_model=VacancyDetail)
async def confirm_link(session: SessionDep, vacancy_id: int) -> VacancyDetail:
    """An unconfirmed auto link becomes like a manual one (spec 004 §3.4)."""
    await _get(session, vacancy_id)
    await groups.confirm(session, vacancy_id)
    return await _detail(session, await _get(session, vacancy_id))


@router.post("/vacancies/{vacancy_id}/link/reject", response_model=VacancyDetail)
async def reject_link(session: SessionDep, vacancy_id: int) -> VacancyDetail:
    """«Не дубль»: out of the group, own data back, never auto-linked with it again."""
    await _get(session, vacancy_id)
    await groups.unlink(session, vacancy_id)
    return await _detail(session, await _get(session, vacancy_id))


@router.post("/groups/{group_id}/confirm", status_code=204)
async def confirm_group(session: SessionDep, group_id: int) -> None:
    await groups.confirm_group(session, group_id)


@router.get("/dedup/status", response_model=DedupStatus)
async def dedup_status(
    session: SessionDep, settings: SettingsDep, source_id: str | None = None
) -> DedupStatus:
    """`source_id`: only the groups to confirm that have vacancies of this source (004 §4)."""
    pending_groups = select(Vacancy.group_id).where(Vacancy.link_pending)
    if source_id is not None:
        pending_groups = select(Vacancy.group_id).where(
            Vacancy.source_id == source_id, Vacancy.group_id.in_(pending_groups.scalar_subquery())
        )
    pending = await session.scalar(
        select(func.count(func.distinct(pending_groups.subquery().c.group_id)))
    )
    stale = await session.scalar(
        select(func.count()).select_from(Vacancy).where(stale_condition(settings.dedup))
    )
    total = await session.scalar(select(func.count()).select_from(Vacancy))
    return DedupStatus(pending_groups=pending or 0, stale=stale or 0, total=total or 0)


@router.get("/dedup/preview", response_model=DedupPreview)
async def dedup_preview(
    session: SessionDep,
    threshold: Annotated[float, Query(ge=0, le=1)],
    same_company_only: bool = False,
) -> DedupPreview:
    """How many vacancies auto-linking would link with these settings (by stored pairs)."""
    return DedupPreview(vacancies=await autolink.preview(session, threshold, same_company_only))


@router.post("/groups/{group_id}/canonical", response_model=VacancyDetail)
async def set_canonical(session: SessionDep, group_id: int, body: LinkRequest) -> VacancyDetail:
    """`other_id` is the vacancy to become canonical."""
    try:
        await groups.set_canonical(session, group_id, body.other_id)
    except groups.GroupError as exc:
        raise HTTPException(422, str(exc)) from exc
    return await _detail(session, await _get(session, body.other_id))
