"""One platform page, several vacancies (spec 023 §3, §3.1).

A vacancy added by a link lives in the `manual` source, its `external_id` is the key of the page
it was loaded from: `<platform>:<id>` or `telegram:<chat>/<post id>`. A source that collects the
same page later makes a vacancy of its own; the two are linked into one position at once,
confirmed: it is the same page, not similar text (spec 004).

Keys of a vacancy: its own page (a platform's `external_id`, a Telegram post's link), plus the
platform vacancy its data was taken from by a link in the post (`raw.follow.target`, spec 005).
"""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import MANUAL_SOURCE_ID
from vacancy_aggregator.db.models import LinkRejection, Source, Vacancy
from vacancy_aggregator.domain import groups
from vacancy_aggregator.telegram_links import parse_post_link

TELEGRAM = "telegram"


def post_url_of(key: str) -> str | None:
    """The canonical post link of a `telegram:` key (collected posts are matched by their link)."""
    if not key.startswith(f"{TELEGRAM}:"):
        return None
    return f"https://t.me/{key.removeprefix(f'{TELEGRAM}:')}"


def followed_key(raw: dict[str, Any] | None, followed_url: str | None) -> str | None:
    """The platform vacancy the data was taken from by a link in the post (spec 005)."""
    if not followed_url:
        return None
    return ((raw or {}).get("follow") or {}).get("target")


def page_keys(
    platform: str,
    external_id: str,
    url: str | None,
    raw: dict[str, Any] | None,
    followed_url: str | None,
) -> set[str]:
    """Keys of the pages a vacancy of a source of `platform` was taken from."""
    keys: set[str] = set()
    if platform == MANUAL_SOURCE_ID:
        if (raw or {}).get("by_link"):
            keys.add(external_id)
    elif platform == TELEGRAM:
        if url and (post := parse_post_link(url)):
            keys.add(post.key)
    else:
        keys.add(f"{platform}:{external_id}")
    if key := followed_key(raw, followed_url):
        keys.add(key)
    return keys


def _follows(keys: Iterable[str]) -> ColumnElement[bool]:
    return and_(
        Vacancy.followed_url.is_not(None), Vacancy.raw["follow"]["target"].astext.in_(list(keys))
    )


def _collected(keys: set[str]) -> ColumnElement[bool]:
    """Collected (not `manual`) vacancies of these pages."""
    conditions = [_follows(keys)]
    for key in keys:
        if url := post_url_of(key):
            telegram = select(Source.id).where(Source.platform == TELEGRAM)
            conditions.append(
                and_(Vacancy.source_id.in_(telegram), func.lower(Vacancy.url) == url.lower())
            )
        else:
            platform, _, external_id = key.partition(":")
            own = select(Source.id).where(Source.platform == platform)
            conditions.append(and_(Vacancy.source_id.in_(own), Vacancy.external_id == external_id))
    return and_(Vacancy.creation_method == "collected", or_(*conditions))


def _added(keys: set[str]) -> ColumnElement[bool]:
    """Vacancies added by a link (`manual`) of these pages."""
    return and_(
        Vacancy.source_id == MANUAL_SOURCE_ID,
        Vacancy.raw["by_link"].is_not(None),
        or_(Vacancy.external_id.in_(list(keys)), _follows(keys)),
    )


async def find_existing(session: AsyncSession, key: str) -> int | None:
    """A stored vacancy of the page (spec 023 §3): collected by a source of the platform (or of
    the Telegram chat) first, then added by a link, then one whose post links to the page."""
    keys = {key}
    for condition in (
        _collected(keys) & ~_follows(keys),
        _added(keys),
        _follows(keys),
    ):
        found = await session.scalar(
            select(Vacancy.id).where(condition).order_by(Vacancy.id).limit(1)
        )
        if found is not None:
            return found
    return None


async def _rejected(session: AsyncSession, a: int, b: int) -> bool:
    return bool(
        await session.scalar(
            select(exists().where(LinkRejection.vacancy_id == a, LinkRejection.other_id == b))
        )
    )


async def link_same_page(session: AsyncSession, vacancy_id: int) -> bool:
    """Link a new vacancy to those of the same page across `manual` and the sources (§3.1):
    into the added one's position, confirmed. A pair the user unlinked before (a rejection) and
    two positions with an application each are left alone. True if linked to any."""
    vacancy = await session.get_one(Vacancy, vacancy_id)
    if vacancy.creation_method == "manual":
        return False
    platform = await session.scalar(select(Source.platform).where(Source.id == vacancy.source_id))
    keys = page_keys(
        platform or vacancy.source_id,
        vacancy.external_id,
        vacancy.url,
        vacancy.raw,
        vacancy.followed_url,
    )
    if not keys:
        return False
    added = vacancy.creation_method == "by_link"
    condition = _collected(keys) if added else _added(keys)
    others = list(
        await session.scalars(
            select(Vacancy.id).where(condition, Vacancy.id != vacancy_id).order_by(Vacancy.id)
        )
    )
    linked = False
    for other_id in others:
        if await _rejected(session, vacancy_id, other_id):
            continue
        current, attached = (vacancy_id, other_id) if added else (other_id, vacancy_id)
        try:
            await groups.link(session, current, attached, manual=False)
        except groups.GroupConflict:
            continue  # an application in both positions: a position has one
        linked = True
    return linked
