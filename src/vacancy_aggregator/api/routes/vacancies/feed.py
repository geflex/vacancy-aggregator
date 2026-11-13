"""The feed: pages, sorting by match, seen marks (spec 001 §8.1, 011 §6)."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from vacancy_aggregator.api.deps import (
    Session,
    SessionDep,
    SettingsDep,
    SkillStoreDep,
)
from vacancy_aggregator.api.routes.vacancies._common import _feed_key, _items, _ranked_filters
from vacancy_aggregator.api.schemas import (
    FeedPage,
    FeedPageQuery,
)
from vacancy_aggregator.cv.match import Experience, Match, match
from vacancy_aggregator.db.models import (
    Vacancy,
)
from vacancy_aggregator.domain import (
    vacancy_views,
)
from vacancy_aggregator.domain.feed import (
    FeedFilters,
    decode_cursor,
    encode_cursor,
    next_cursor,
    ranked_ids,
)
from vacancy_aggregator.matching.query import QuerySyntaxError
from vacancy_aggregator.skills.registry import Registry

router = APIRouter(tags=["vacancies"])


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
        rows, sort = await vacancy_views.feed_rows(
            session, filters, sort, query.cursor, query.limit, ascending=query.order == "asc"
        )
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    page = rows[: query.limit]
    total = None
    if query.cursor is None:
        total = await vacancy_views.feed_total(session, filters)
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
    session: Session, vacancies: list[Vacancy], mine: Experience, registry: Registry
) -> dict[int, Match | None]:
    """The score of each vacancy by its position's skills (spec 011 §6.2)."""
    if not mine or not vacancies:
        return {}
    group_ids = {v.group_id for v in vacancies}
    merged = await vacancy_views.merged_by_group(session, group_ids)
    return {
        v.id: match((merged.get(v.group_id) or {}).get("skills"), mine, registry) for v in vacancies
    }


async def _match_page(
    session: Session,
    filters: FeedFilters,
    query: FeedPageQuery,
    mine: Experience,
    registry: Registry,
) -> FeedPage:
    """Sorted by the score: every filtered vacancy is scored, the page is an offset into them."""
    try:
        rows = await vacancy_views.match_rows(session, filters)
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
    by_id = await vacancy_views.vacancies_by_id(session, page_ids)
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
    await vacancy_views.mark_seen(session, feed_key)
