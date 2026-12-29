"""Returning a hidden position when the employer changes a hiding reason (spec 029 §4).

Checked on an employer's edit only (028 §2): our extraction, parsing and manual edits make no
revisions, so they never return anything. The employer's values before and after are both
computed by today's code from the old and the new input data (§4.2).
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import HidingSettings
from vacancy_aggregator.config.store import current_language_settings
from vacancy_aggregator.db.models import Exclusion, Vacancy, VacancyGroup
from vacancy_aggregator.domain import groups
from vacancy_aggregator.domain.hide_reasons import (
    SALARY,
    TEXT,
    employer_metadata,
    field_value,
    improved,
    watched,
    watched_reasons,
)
from vacancy_aggregator.domain.revisions import Recorded
from vacancy_aggregator.vacancy import NormalizedVacancy


def _manual(vacancy: Vacancy, field: str) -> Any:
    """The manual value of the field, shown next to the employer's change (§4.2)."""
    manual = vacancy.manual_metadata or {}
    if field == SALARY:
        return field_value(manual, SALARY)
    return manual.get(field)


def changed_fields(
    vacancy: Vacancy,
    group: VacancyGroup,
    recorded: Recorded,
    item: NormalizedVacancy,
    hiding: HidingSettings,
    allowed_languages: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """The watched fields the employer changed in this revision, as `returned_changes` items.
    `allowed_languages` — for «better» of the language (spec 030 §7); default: settings.yaml."""
    revision = recorded.revision
    fields = watched(group.hide_reasons, hiding)
    if not revision.edited or not fields:
        return []
    if allowed_languages is None:
        allowed_languages = current_language_settings().allowed
    old_metadata, new_metadata = employer_metadata(recorded.old), employer_metadata(item)
    snapshot = (group.hide_snapshot or {}).get(str(vacancy.id), {})
    changes = []
    for field, reason in fields.items():
        if field == TEXT:
            if TEXT not in revision.changes:
                continue
            old = new = None  # the text itself is in the revision
        else:
            old, new = field_value(old_metadata, field), field_value(new_metadata, field)
            # An edit back to the value the position was hidden with is no change (§4.2 p.2).
            if old == new or (field in snapshot and snapshot[field] == new):
                continue
            if hiding.mode_for(reason) == "better" and not improved(
                field, old, new, allowed_languages
            ):
                continue
        changes.append(
            {
                "vacancy_id": vacancy.id,
                "revision_id": revision.id,
                "field": field,
                "old": old,
                "new": new,
                "manual": _manual(vacancy, field),
            }
        )
    return changes


async def check(
    session: AsyncSession,
    vacancy: Vacancy,
    recorded: Recorded,
    item: NormalizedVacancy,
    hiding: HidingSettings,
    now: datetime,
) -> bool:
    """After a revision of a vacancy: return its hidden position if a watched field changed
    (§4.3). True if it was returned."""
    group = await session.get_one(VacancyGroup, vacancy.group_id)
    if not group.hidden:
        return False
    changes = changed_fields(vacancy, group, recorded, item, hiding)
    if not changes:
        return False
    groups.set_hidden(group, False)
    group.returned_at, group.returned_changes = now, changes
    return True


async def due_hidden(
    session: AsyncSession,
    source_id: str,
    hiding: HidingSettings,
    *,
    now: datetime,
    max_age: timedelta,
    interval: timedelta,
    limit: int,
) -> list[Vacancy]:
    """Vacancies of the source in hidden positions with watched reasons, due to be opened again
    (§4.4): young enough, not opened within `interval`, archived ones too; the longest unopened
    first. «Opened» is the last check by its own link (spec 036 §6.4)."""
    reasons = watched_reasons(hiding)
    if not reasons or limit <= 0:
        return []
    checked = Vacancy.checked_at
    rows = await session.scalars(
        select(Vacancy)
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .where(
            Vacancy.source_id == source_id,
            Vacancy.creation_method == "collected",
            VacancyGroup.hidden.is_(True),
            VacancyGroup.hide_reasons.overlap(reasons),
            func.coalesce(Vacancy.published_at, Vacancy.first_seen_at) >= now - max_age,
            (checked.is_(None)) | (checked <= now - interval),
            ~exists().where(
                Exclusion.source_id == Vacancy.source_id,
                Exclusion.external_id == Vacancy.external_id,
            ),
        )
        .order_by(checked.asc().nulls_first(), Vacancy.id)
        .limit(limit)
    )
    return list(rows)
