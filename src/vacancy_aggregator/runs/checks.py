"""One recheck of a stored vacancy by its own link (spec 036 §5, §6.4).

The result of `fetch_one` is applied here, shared by set-based rechecking, hidden vacancies and the
manual «Обновить»: a successful page resets the misses, an explicit archive closes at once, and an
uncertain miss closes only after the source's threshold.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config import Settings
from vacancy_aggregator.config.models import SourceConfig
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import revisions
from vacancy_aggregator.domain.deletion import discard_unmatched_cards
from vacancy_aggregator.domain.revisions import Kind, RevisionOrigin
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.matching.keywords import match_keywords
from vacancy_aggregator.runs.follow import keyword_text
from vacancy_aggregator.vacancy import NormalizedVacancy

log = logging.getLogger(__name__)


@dataclass
class CheckResult:
    discarded: bool = False
    updated: bool = False
    closed: bool = False
    returned: bool = False
    miss: int = 0  # the miss number, when the check did not confirm the vacancy
    archived: bool = False  # archived by this check
    extracted: dict[str, Any] | None = None  # the metadata of the page (spec 039 §4.2)


async def apply_item(
    session: AsyncSession,
    vacancy: Vacancy,
    item: NormalizedVacancy,
    source: SourceConfig,
    settings: Settings,
    *,
    run_id: int | None,
    now: datetime,
    kind: Kind = "collect",
) -> CheckResult:
    """The platform served the vacancy: store it; an archive page closes it immediately."""
    was_archived = vacancy.is_archived
    item.external_id = vacancy.external_id
    if vacancy.partially_fetched and not item.is_archived:
        (match,) = await match_keywords(
            session,
            [keyword_text(item)],
            settings.keywords_for(source),
            settings.exclude_keywords_for(source),
        )
        since = now - settings.max_age_for(source)
        too_old = item.published_at is not None and item.published_at < since
        if too_old or not match.accepts_card(partial=item.partially_fetched):
            protected = await discard_unmatched_cards(
                session, source_id=source.id, external_ids={vacancy.external_id}
            )
            if not protected:
                return CheckResult(discarded=True)
    own = [u for u in [item.metadata.get("tg.channel")] if u]
    text = f"{item.title}\n{item.description_text or ''}"
    extracted = extract_metadata(text, ignore_usernames=own)
    upserted = await upsert_vacancy(
        session,
        source.id,
        item,
        extracted,
        dedup=settings.dedup,
        revision=RevisionOrigin(run_id, kind),
        hiding=settings.hiding,
    )
    closed = item.is_archived and not was_archived
    return CheckResult(
        updated=upserted.status == "updated",
        closed=closed,
        returned=upserted.returned,
        extracted=extracted,
    )


async def apply_miss(
    session: AsyncSession,
    vacancy: Vacancy,
    source: SourceConfig,
    settings: Settings,
    *,
    run_id: int | None,
    now: datetime,
) -> CheckResult:
    """The check did not confirm the vacancy: count it; close at the threshold."""
    vacancy.checked_at = now
    if vacancy.is_archived:  # an archived hidden vacancy stays archived; no second close
        vacancy.misses = 0
        return CheckResult()
    vacancy.misses += 1
    threshold = settings.archive_misses_for(source)
    if vacancy.misses < threshold:
        log.info("vacancy %s: not confirmed (%d of %d)", vacancy.id, vacancy.misses, threshold)
        return CheckResult(miss=vacancy.misses)
    await revisions.record_closed(session, vacancy, run_id, now)
    vacancy.is_archived = True
    vacancy.misses = 0
    return CheckResult(closed=True, archived=True)


async def apply_gone(
    session: AsyncSession, vacancy: Vacancy, run_id: int | None, now: datetime
) -> CheckResult:
    """The platform gave a definitive «no such vacancy»: close at once."""
    vacancy.checked_at = now
    closed = not vacancy.is_archived
    if closed:
        await revisions.record_closed(session, vacancy, run_id, now)
    vacancy.is_archived = True
    vacancy.misses = 0
    return CheckResult(closed=closed, archived=closed)
