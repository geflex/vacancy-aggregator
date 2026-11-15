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
from vacancy_aggregator.cv.match import Experience
from vacancy_aggregator.domain import (
    skill_match,
    vacancy_views,
)
from vacancy_aggregator.domain.feed import (
    FeedFilters,
    decode_cursor,
    encode_cursor,
    next_cursor,
)
from vacancy_aggregator.matching.query import QuerySyntaxError

router = APIRouter(tags=["vacancies"])


@router.get("/vacancies", response_model=FeedPage)
async def feed(
    session: SessionDep,
    store: SkillStoreDep,
    settings: SettingsDep,
    query: Annotated[FeedPageQuery, Query()],
) -> FeedPage:
    filters, mine = await _ranked_filters(session, settings, store, query)
    sort = query.sort
    if sort == "match" and not mine:  # an empty profile: nothing to rank by (spec 011 §6.3)
        sort = "published"
    if sort == "match":
        return await _match_page(session, filters, query, mine)
    try:
        rows, sort, total = await vacancy_views.feed_rows(
            session, filters, sort, query.cursor, query.limit, ascending=query.order == "asc"
        )
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    page = rows[: query.limit]
    vacancies = [r.Vacancy for r in page]
    items = await _items(
        session,
        vacancies,
        feed_key=_feed_key(query.source_id),
        ranks={r.Vacancy.id: float(r.rank) for r in page} if sort == "relevance" else None,
        matches=await skill_match.page_matches(
            session, [v.id for v in vacancies], mine, filters.match_floor
        ),
    )
    return FeedPage(
        items=items, next_cursor=next_cursor(rows, sort, query.cursor, query.limit), total=total
    )


async def _match_page(
    session: Session, filters: FeedFilters, query: FeedPageQuery, mine: Experience
) -> FeedPage:
    """Sorted by the score: the database sorts and cuts the page, an offset into the filtered
    vacancies (spec 011 §6.8)."""
    try:
        pos = decode_cursor(query.cursor)
        offset = int(pos["o"]) if pos else 0
        ids, total = await vacancy_views.match_page_ids(
            session, filters, offset, query.limit, ascending=query.order == "asc"
        )
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    page_ids = ids[: query.limit]
    by_id = await vacancy_views.vacancies_by_id(session, page_ids)
    items = await _items(
        session,
        [by_id[i] for i in page_ids],
        feed_key=_feed_key(query.source_id),
        matches=await skill_match.page_matches(session, page_ids, mine, filters.match_floor),
    )
    more = len(ids) > query.limit
    return FeedPage(
        items=items,
        next_cursor=encode_cursor({"o": offset + query.limit}) if more else None,
        total=(total or 0) if query.cursor is None else None,
    )


@router.post("/feeds/{feed_key}/seen", status_code=204)
async def mark_seen(session: SessionDep, feed_key: str) -> None:
    await vacancy_views.mark_seen(session, feed_key)
