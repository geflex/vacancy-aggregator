"""History of a vacancy on the platform (spec 028): what the platform changed, and when.

The platform's data (§3.1) of the stored vacancy and of the new item are compared; if they
differ, the stored input data are parsed again with today's code (§3.5) — what still differs is
the platform's change, the rest is a change of our parsing. Extracted metadata, registries and
manual edits never make a revision (§3.2).
"""

import json
import logging
import re
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.connectors.base import Visit
from vacancy_aggregator.connectors.inputs import reparse
from vacancy_aggregator.db.models import (
    Exclusion,
    Vacancy,
    VacancyGroup,
    VacancyInput,
    VacancyRevision,
)
from vacancy_aggregator.vacancy import NormalizedVacancy

log = logging.getLogger(__name__)

Kind = Literal["collect", "refresh", "by_link", "closed"]

# Keys of `source_metadata` that come from our registries, not the platform as is: the skills
# (normalized; the platform's own names are compared instead) and the place (spec 022).
_DERIVED_KEYS = ("skills", "place")
# Changes that are no edit of the vacancy itself (§2): closing, reopening, republishing.
NOT_EDITS = frozenset({"is_archived", "published_at"})
_TEXT_FIELDS = ("title", "description_text")
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class RevisionOrigin:
    """Where an update comes from (§3.3): the run and the kind of it."""

    run_id: int | None
    kind: Kind


def _empty(value: Any) -> bool:
    """As `build_source_metadata` drops platform values."""
    return value is None or value == "" or value == []


def _json(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _skills(names: list[str] | None) -> list[str] | None:
    return sorted(set(names)) if names else None


def _data(
    fields: Mapping[str, Any], metadata: Mapping[str, Any], skills: list[str] | None
) -> dict[str, Any]:
    data = {k: _json(v) for k, v in fields.items()}
    data |= {f"meta.{k}": v for k, v in metadata.items() if k not in _DERIVED_KEYS}
    data["platform_skills"] = _skills(skills)
    return data


def _fields(v: Vacancy | NormalizedVacancy) -> dict[str, Any]:
    return {
        "title": v.title,
        "description_text": v.description_text,
        "url": v.url,
        "followed_url": v.followed_url,
        "published_at": v.published_at,
        "is_archived": v.is_archived,
    }


def stored_data(vacancy: Vacancy) -> dict[str, Any]:
    """The platform's data of a stored vacancy (§3.1)."""
    origin = vacancy.metadata_origin
    metadata = {
        k: v for k, v in vacancy.source_metadata.items() if origin.get(k, "platform") == "platform"
    }
    return _data(_fields(vacancy), metadata, vacancy.platform_skills)


def item_data(item: NormalizedVacancy) -> dict[str, Any]:
    """The platform's data of a collected item (§3.1): its metadata as the connector gave it."""
    metadata = {k: v for k, v in item.metadata.items() if not _empty(v)}
    names = [s["name"] for s in item.metadata.get("skills") or [] if s.get("name")]
    return _data(_fields(item), metadata, names)


def _comparable(name: str, value: Any) -> Any:
    if name in _TEXT_FIELDS and isinstance(value, str):
        return _SPACES.sub(" ", value).strip()
    return value


def diff(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """`{field: {"old", "new"}}` of the fields that differ; spaces in texts don't count."""
    changes = {}
    for name in sorted(old.keys() | new.keys()):
        a, b = old.get(name), new.get(name)
        if _comparable(name, a) != _comparable(name, b):
            changes[name] = {"old": a, "new": b}
    return changes


def is_edit(changes: Mapping[str, Any]) -> bool:
    return bool(changes.keys() - NOT_EDITS)


def pack(inputs: dict[str, Any]) -> bytes:
    return zlib.compress(json.dumps(inputs, ensure_ascii=False).encode(), 6)


def unpack(data: bytes) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(zlib.decompress(data))
    return result


async def save_inputs(session: AsyncSession, vacancy_id: int, inputs: dict[str, Any]) -> None:
    """The vacancy's last input data (§3.5), replacing the previous ones."""
    values = {
        "vacancy_id": vacancy_id,
        "fetched_at": datetime.fromisoformat(inputs["fetched_at"]),
        "gone_at": None,
        "card_title": inputs.get("card_title"),
        "data": pack(inputs),
    }
    stmt = insert(VacancyInput).values(**values)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[VacancyInput.vacancy_id],
            set_={
                **{k: stmt.excluded[k] for k in ("fetched_at", "gone_at", "data")},
                # Opened by its own link (a refresh): the search title seen before stays.
                "card_title": func.coalesce(stmt.excluded.card_title, VacancyInput.card_title),
            },
        )
    )


async def _old_item(session: AsyncSession, vacancy_id: int) -> NormalizedVacancy | None:
    """The stored input data parsed by today's code; None without them or if they fail."""
    row = await session.get(VacancyInput, vacancy_id)
    if row is None:
        return None
    try:
        item = reparse(unpack(row.data))
    except Exception:
        log.warning("vacancy %s: stored input data failed to parse", vacancy_id, exc_info=True)
        return None
    if item is None:
        return None
    if row.gone_at is not None:  # closed since: the old page still shows it open (§3.3)
        item.is_archived = True
    return item


def _source_switched(old: NormalizedVacancy, new: NormalizedVacancy) -> bool:
    """The post's data came from its post alone on one side and from the platform page it links
    to on the other (§3.5): a post compared with a page tells nothing of the employer."""
    return (old.followed_url is None) != (new.followed_url is None)


@dataclass(frozen=True)
class Recorded:
    """A revision and the old input data parsed by today's code (spec 029 §4.2 compares the
    employer's values of both)."""

    revision: VacancyRevision
    old: NormalizedVacancy


async def record(
    session: AsyncSession,
    vacancy: Vacancy,
    item: NormalizedVacancy,
    origin: RevisionOrigin,
    now: datetime,
) -> Recorded | None:
    """Before the vacancy takes the item's data: a revision of what the platform changed."""
    new = item_data(item)
    if not diff(stored_data(vacancy), new):
        return None
    old_item = await _old_item(session, vacancy.id)
    if old_item is None or _source_switched(old_item, item):
        return None
    changes = diff(item_data(old_item), new)
    if not changes:
        return None
    revision = VacancyRevision(
        vacancy_id=vacancy.id,
        changed_at=now,
        run_id=origin.run_id,
        kind=origin.kind,
        edited=is_edit(changes),
        changes=changes,
    )
    session.add(revision)
    await session.flush()  # its id goes into the position's «returned» (spec 029 §4.3)
    return Recorded(revision, old_item)


async def record_closed(
    session: AsyncSession, vacancy: Vacancy, run_id: int | None, now: datetime
) -> None:
    """The platform has no such vacancy any more (§3.3): `closed`, unless already archived.
    The stored input data are marked gone — parsed again, they mean «closed»."""
    if not vacancy.is_archived:
        session.add(
            VacancyRevision(
                vacancy_id=vacancy.id,
                changed_at=now,
                run_id=run_id,
                kind="closed",
                edited=False,
                changes={"is_archived": {"old": False, "new": True}},
            )
        )
    row = await session.get(VacancyInput, vacancy.id)
    if row is not None and row.gone_at is None:
        row.gone_at = now


async def visit(
    session: AsyncSession,
    source_id: str,
    external_id: str,
    title: str | None,
    published_at: datetime | None,
    *,
    window: timedelta,
    interval: timedelta,
    now: datetime,
) -> Visit:
    """What a run does with a search card (§3.6). Known: stored with a description (else it is
    opened again as new, as before) or excluded. In the window: published (by the card, else as
    stored, else first seen) less than `window` ago. Due: input data older than `interval`, none,
    or the card's title changed since it was last opened from the search."""
    excluded = await session.scalar(
        select(
            exists().where(Exclusion.source_id == source_id, Exclusion.external_id == external_id)
        )
    )
    if excluded:
        return Visit.KNOWN
    row = (
        await session.execute(
            select(
                Vacancy.published_at,
                Vacancy.first_seen_at,
                Vacancy.description_text.is_not(None).label("complete"),
                VacancyGroup.hidden,
                VacancyInput.fetched_at,
                VacancyInput.card_title,
            )
            .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
            .outerjoin(VacancyInput, VacancyInput.vacancy_id == Vacancy.id)
            .where(Vacancy.source_id == source_id, Vacancy.external_id == external_id)
        )
    ).one_or_none()
    if row is None or not row.complete:
        return Visit.NEW
    published = published_at or row.published_at or row.first_seen_at
    if not window or published < now - window:
        return Visit.KNOWN
    if row.hidden:
        return Visit.WINDOW
    renamed = title is not None and row.card_title is not None and title != row.card_title
    if row.fetched_at is None or row.fetched_at <= now - interval or renamed:
        return Visit.RECHECK
    return Visit.WINDOW


async def list_revisions(session: AsyncSession, vacancy_id: int) -> list[VacancyRevision]:
    rows = await session.scalars(
        select(VacancyRevision)
        .where(VacancyRevision.vacancy_id == vacancy_id)
        .order_by(VacancyRevision.changed_at.desc(), VacancyRevision.id.desc())
    )
    return list(rows)


async def summary(session: AsyncSession, vacancy_id: int) -> tuple[int, datetime | None]:
    """The number of revisions and the time of the last employer's edit (None: no edits)."""
    row = (
        await session.execute(
            select(
                func.count(),
                func.max(VacancyRevision.changed_at).filter(VacancyRevision.edited),
            ).where(VacancyRevision.vacancy_id == vacancy_id)
        )
    ).one()
    return row[0], row[1]
