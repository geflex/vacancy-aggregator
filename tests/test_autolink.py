"""Stored similar pairs and auto-linking (spec 004)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.config.models import DedupSettings
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import LinkRejection, Vacancy, VacancyGroup, VacancySimilarity
from vacancy_aggregator.domain import autolink, groups
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.similarity.search import find_similar

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    "keywords: [python]\nsources:\n  - {id: hh, platform: hh}\n  - {id: tg, platform: telegram,"
    " url: 'https://t.me/abcd_jobs'}\n",
    Path("settings.yaml"),
).settings
DEDUP = DedupSettings()  # suggestions from 0.6, auto-linking from 0.7
TEXT = (
    "Ищем Senior Python разработчика в команду платёжного сервиса. Стек: Django, PostgreSQL,"
    " Kafka, Kubernetes. Удалённо, полный день, зарплата от 300 000 рублей, белая."
)
OTHER = "Требуется Java разработчик в офис в Минске, Spring Boot, Oracle, микросервисы, банк."
T0 = datetime(2026, 10, 1, tzinfo=UTC)


async def add(
    s: AsyncSession,
    external_id: str,
    title: str,
    text: str | None = TEXT,
    *,
    source: str = "hh",
    company: str | None = None,
    dedup: DedupSettings | None = DEDUP,
) -> int:
    item = NormalizedVacancy(
        external_id=external_id,
        title=title,
        description_text=text,
        published_at=T0,
        metadata={"company": company} if company else {},
    )
    result = await upsert_vacancy(s, source, item, dedup=dedup)
    # first_seen_at follows the order the vacancies were added in
    await s.execute(
        update(Vacancy)
        .where(Vacancy.id == result.vacancy_id)
        .values(first_seen_at=T0 + timedelta(minutes=int(external_id)))
    )
    return result.vacancy_id


@pytest.fixture
async def s(db: async_sessionmaker[AsyncSession]):
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        yield session


async def get(s: AsyncSession, vacancy_id: int) -> Vacancy:
    return await s.get_one(Vacancy, vacancy_id, populate_existing=True)


async def pos(s: AsyncSession, vacancy_id: int) -> VacancyGroup:
    vacancy = await get(s, vacancy_id)
    return await s.get_one(VacancyGroup, vacancy.group_id, populate_existing=True)


async def linked(s: AsyncSession, vacancy_id: int) -> bool:
    return not await groups.is_alone(s, await get(s, vacancy_id))


async def test_new_duplicate_is_linked_unconfirmed(s) -> None:
    a = await add(s, "1", "Senior Python Developer")
    await groups.share(s, await get(s, a), hidden=True, priority=3)
    java = await add(s, "2", "Java разработчик", OTHER)
    b = await add(s, "3", "Senior Python Developer", source="tg")

    va, vb = await get(s, a), await get(s, b)
    assert va.group_id == vb.group_id
    assert (vb.link_pending, va.link_pending) == (True, False)
    assert vb.link_score >= 0.7
    position = await pos(s, b)
    assert (position.hidden, position.priority) == (True, 3)  # shared data (spec 002 §3 p.8)
    assert vb.pre_link == {"priority": None, "notes": "", "hidden": False}
    group = await s.scalar(select(Vacancy.group_id).where(Vacancy.id == a))
    assert position.canonical_vacancy_id == a  # the earlier one
    assert not await linked(s, java)

    # Pairs are stored both ways and «Похожие» reads them.
    pairs = set(await s.execute(select(VacancySimilarity.vacancy_id, VacancySimilarity.other_id)))
    assert {(a, b), (b, a)} <= pairs
    c = await add(s, "4", "Senior Python Developer")  # joins the existing group
    assert (await get(s, c)).group_id == group
    found = await find_similar(s, java, threshold=0.0, limit=5, dedup=DEDUP)
    assert found == []  # nothing ≥ 0.6 for the java one


async def test_without_description_or_off_or_other_company(s) -> None:
    await add(s, "1", "Senior Python Developer", company="Acme")
    lone = await add(s, "2", "Senior Python Developer", None)
    assert not await linked(s, lone)
    off = await add(s, "3", "Senior Python Developer", company="Acme", dedup=DEDUP.model_copy(
        update={"auto_link_threshold": None}
    ))  # fmt: skip
    assert not await linked(s, off)
    strict = DEDUP.model_copy(update={"auto_link_same_company_only": True})
    other = await add(s, "4", "Senior Python Developer", company="Globex", dedup=strict)
    assert not await linked(s, other)
    same = await add(s, "5", "Senior Python Developer", company=" acme ", dedup=strict)
    assert await linked(s, same)


async def test_same_company_is_by_the_registry(s) -> None:
    """`Водород` and `ЗАО Водород` are one company (spec 021 §9 p.5)."""
    strict = DEDUP.model_copy(update={"auto_link_same_company_only": True})
    await add(s, "1", "Senior Python Developer", company="Водород", dedup=strict)
    same = await add(s, "2", "Senior Python Developer", company="ЗАО Водород", dedup=strict)
    assert await linked(s, same)
    other = await add(s, "3", "Senior Python Developer", company="VADAROD", dedup=strict)
    assert not await linked(s, other)  # a transliteration is only a hint


async def test_reject_restores_and_is_remembered_confirm_and_manual_link(s) -> None:
    a = await add(s, "1", "Senior Python Developer")
    b = await add(s, "2", "Senior Python Developer", source="tg")
    await groups.share(s, await get(s, b), notes="общие", priority=5)

    await groups.unlink(s, b)  # «Не дубль»
    va, vb = await get(s, a), await get(s, b)
    assert va.group_id != vb.group_id and not await linked(s, a)
    pa, pb = await pos(s, a), await pos(s, b)
    assert (pb.priority, pb.notes, vb.link_pending, vb.pre_link) == (None, "", False, None)
    assert (pa.priority, pa.notes) == (None, "")  # the pair's other one, too
    assert await s.scalar(select(func.count()).select_from(LinkRejection)) == 2
    assert await autolink.apply_settings(s, DEDUP) == 0  # not linked again

    await groups.link(s, a, b)  # a manual link forgets the rejection and is confirmed
    assert await s.scalar(select(func.count()).select_from(LinkRejection)) == 0
    assert not (await get(s, b)).link_pending

    c = await add(s, "3", "Senior Python Developer")
    assert (await get(s, c)).link_pending
    await groups.confirm(s, c)
    vc = await get(s, c)
    assert (vc.link_pending, vc.link_score, vc.pre_link) == (False, None, None)
    assert all(
        v.pre_link is None
        for v in await s.scalars(select(Vacancy).where(Vacancy.group_id == vc.group_id))
    )


async def test_settings_change_drops_and_links(s) -> None:
    a = await add(s, "1", "Senior Python Developer")
    b = await add(s, "2", "Senior Python Developer", source="tg")
    await groups.confirm(s, b)
    c = await add(s, "3", "Senior Python Developer")
    # As if c were a looser duplicate: 0.75 to everyone.
    await s.execute(update(Vacancy).where(Vacancy.id == c).values(link_score=0.75))
    pair = VacancySimilarity
    await s.execute(
        update(pair).where((pair.vacancy_id == c) | (pair.other_id == c)).values(score=0.75)
    )

    stricter = DEDUP.model_copy(update={"auto_link_threshold": 0.8})
    await autolink.apply_settings(s, stricter)
    vc = await get(s, c)
    assert (await linked(s, c), vc.link_pending) == (False, False)  # dropped, below 0.8 …
    assert await s.scalar(select(func.count()).select_from(LinkRejection)) == 0  # … not rejected
    assert (await get(s, b)).group_id == (await get(s, a)).group_id  # confirmed: kept
    assert await autolink.state_matches(s, stricter)
    assert not await autolink.state_matches(s, DEDUP)
    assert await autolink.apply_settings(s, DEDUP) == 1  # back to 0.7: linked again
    assert (await get(s, c)).link_pending

    assert await autolink.preview(s, 0.7, False) == 0  # everything is in groups now
    await groups.unlink(s, c, remember=False)
    assert await autolink.preview(s, 0.7, False) == 1


async def test_maintain_recomputes_stale_and_links(db) -> None:
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        a = await add(s, "1", "Senior Python Developer", dedup=None)  # e.g. before migration
        b = await add(s, "2", "Senior Python Developer", source="tg", dedup=None)
    assert await autolink.maintain(db, DEDUP) == (2, 1)
    assert await autolink.maintain(db, DEDUP) == (0, 0)  # nothing to do
    async with db() as s:
        assert (await get(s, a)).group_id == (await get(s, b)).group_id
    # A lower suggestion threshold makes all pairs stale.
    lower = DEDUP.model_copy(update={"similarity_threshold": 0.5})
    assert (await autolink.maintain(db, lower))[0] == 2


@pytest.mark.parametrize("flip_at", range(1, 15))
@pytest.mark.parametrize("direction", ["off", "on"])
async def test_settings_changed_during_maintain(db, monkeypatch, flip_at, direction) -> None:
    """Whenever the settings change during a pass, the result follows the new ones (§3.5)."""
    monkeypatch.setattr(autolink, "RECOMPUTE_BATCH", 2)  # more points to change at
    off = DEDUP.model_copy(update={"auto_link_threshold": None})
    before, after = (DEDUP, off) if direction == "off" else (off, DEDUP)
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        for n, (title, text) in enumerate(
            [("Senior Python Developer", TEXT), ("Java разработчик", OTHER), ("QA", TEXT[::-1])]
        ):
            await add(s, f"{2 * n + 1}", title, text, dedup=None)
            await add(s, f"{2 * n + 2}", title, text, source="tg", dedup=None)
    calls = 0

    def current() -> DedupSettings:
        nonlocal calls
        calls += 1
        return before if calls < flip_at else after

    recomputed, linked = await autolink.maintain(db, current)
    # A change after the pass was committed is the next pass's job (the worker wakes up again).
    result = after if calls >= flip_at else before
    assert recomputed == 6
    async with db() as s:
        positions = await s.scalar(select(func.count(func.distinct(Vacancy.group_id))))
        assert positions == (6 if result is off else 3)
        assert await autolink.state_matches(s, result)
    assert linked == (0 if result is off else 3)
    if flip_at <= 3:
        assert result is after  # changed during the pass


async def test_unconfirmed_vacancy_is_not_merged_until_confirmed(s) -> None:
    a = await add(s, "1", "Senior Python Developer", company="Acme")
    b = await add(s, "2", "Senior Python Developer", source="tg", company="Globex")
    assert (await get(s, b)).link_pending
    position = await pos(s, a)
    assert (position.merged["company"], position.conflicts) == ("Acme", [])  # spec 006 §3.1
    await groups.confirm(s, b)
    assert (await pos(s, a)).conflicts == ["company"]
