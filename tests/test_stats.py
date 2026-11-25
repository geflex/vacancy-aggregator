"""Apply deadline, daily goal, stats by day (spec 014)."""

from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.api.deps import get_session, get_store
from vacancy_aggregator.config import Settings
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.models import Application, SettingHistory, Source, Vacancy
from vacancy_aggregator.domain import groups, position_sync, stats
from vacancy_aggregator.domain.sources import sync_sources

MINSK = ZoneInfo("Europe/Minsk")
MIN = date.min


def d(day: int, month: int = 10) -> date:
    return date(2026, month, day)


def at(day: int, hour: int = 10, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute, tzinfo=MINSK)


def settings(deadline: int = 5, goal: int = 3) -> Settings:
    return Settings(
        keywords=["python"],
        timezone="Europe/Minsk",
        applications={"deadline_days": deadline, "daily_goal": goal},
    )


# --- pure ---------------------------------------------------------------------------------------


def test_last_day_without_changes() -> None:
    assert stats.last_day(d(1), [(MIN, 5)]) == d(6)


def test_last_day_deadline_increased() -> None:
    history = [(MIN, 5), (d(4), 7)]
    assert stats.last_day(d(1), history) == d(8)  # still open on the 4th: the new deadline
    assert stats.last_day(d(25, 9), history) == d(30, 9)  # expired before: stays, not again


def test_last_day_deadline_decreased() -> None:
    history = [(MIN, 7), (d(4), 3)]
    assert stats.last_day(d(29, 9), history) == d(4)  # past by the new one: the day of the change
    assert stats.last_day(d(3), history) == d(6)


def test_last_day_several_changes() -> None:
    history = [(MIN, 2), (d(3), 10), (d(5), 1)]
    assert stats.last_day(d(2), history) == d(5)  # 10 from the 3rd, then 1 from the 5th: past
    assert stats.last_day(d(5), history) == d(6)


def test_value_on() -> None:
    history = [(MIN, 3), (d(5), 5)]
    assert stats.value_on(history, d(4)) == 3
    assert stats.value_on(history, d(5)) == 5
    assert stats.value_on([], d(5)) is None


def test_settings_validation() -> None:
    assert settings().zone == MINSK
    with pytest.raises(ValueError, match="time zone"):
        Settings(keywords=["python"], timezone="Mars/Olympus")
    with pytest.raises(ValueError):
        Settings(keywords=["python"], applications={"deadline_days": 0})


# --- database -----------------------------------------------------------------------------------


@pytest.fixture
async def clean(db: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    """A clean database (counts are over all vacancies), rolled back after the test."""
    async with db() as session:
        yield session
        await session.rollback()


async def _history(session: AsyncSession) -> list[tuple[str, date, int]]:
    rows = await session.execute(
        select(SettingHistory.key, SettingHistory.day, SettingHistory.value).order_by(
            SettingHistory.key, SettingHistory.day
        )
    )
    return [tuple(r) for r in rows]


@pytest.mark.db
async def test_record_history(clean: AsyncSession) -> None:
    session = clean
    await stats.record_history(session, settings(5, 3), d(1))
    await stats.record_history(session, settings(5, 3), d(2))  # unchanged: nothing new
    await stats.record_history(session, settings(7, 3), d(3))
    await stats.record_history(session, settings(6, 3), d(3))  # the same day: one row
    assert await _history(session) == [
        ("daily_goal", MIN, 3),
        ("deadline_days", MIN, 5),
        ("deadline_days", d(3), 6),
    ]


def _application(vacancy: Vacancy, applied_at: datetime) -> Application:
    return Application(
        vacancy_id=vacancy.id,
        applied_at=applied_at,
        stage="applied",
        resume_name="cv.pdf",
        resume_type="application/pdf",
        resume_size=1,
        resume_path="cv.pdf",
    )


async def _vacancies(session: AsyncSession) -> dict[str, Vacancy]:
    session.add(Source(id="hh", platform="hh", name="hh.ru"))
    made: dict[str, Vacancy] = {}

    def add(name: str, published: datetime | None, **kwargs) -> Vacancy:
        kwargs.setdefault("first_seen_at", published and published + timedelta(hours=1))
        v = Vacancy(
            source_id="hh",
            external_id=name,
            title=name,
            published_at=published,
            first_published_at=published,
            last_published_at=published,
            **kwargs,
        )
        position_sync.new_vacancy(session, v)
        made[name] = v
        return v

    add("plain", at(1))  # last day the 6th
    add("first", at(1))
    add("in-time", at(1))  # applied on its last day
    add("late", at(1))  # applied after it
    add("hidden", at(1))
    add("archived", at(1), is_archived=True)
    add("unpublished", None, first_seen_at=at(2))  # by first_seen_at: the 7th
    await position_sync.apply(session)
    made["hidden"].group.hidden = True
    made["hidden"].group.hidden_at = at(4, 0, 30)  # the 3rd in UTC
    # A later publication of the same position keeps it open until the 8th.
    add("second", at(3), group_id=made["first"].group_id)
    await session.flush()
    session.add(_application(made["in-time"], at(6, 23, 30)))
    session.add(_application(made["late"], at(7, 0, 30)))  # the 6th in UTC
    await session.flush()
    return made


@pytest.mark.db
async def test_expired_positions(clean: AsyncSession) -> None:
    session = clean
    v = await _vacancies(session)
    s = settings()
    await stats.record_history(session, s, d(1))
    expired = await stats.expired_positions(session, s, d(1), d(10))
    assert expired == {
        d(6): {v["plain"].group_id, v["late"].group_id},
        d(7): {v["unpublished"].group_id},
        d(8): {v["first"].group_id},
    }


@pytest.mark.db
async def test_daily_stats(clean: AsyncSession) -> None:
    session = clean
    await _vacancies(session)
    await stats.record_history(session, settings(5, 3), d(1))
    await stats.record_history(session, settings(5, 5), d(7))  # the goal raised on the 7th
    rows = {r.day: r for r in await stats.daily_stats(session, settings(5, 5), d(1), d(8))}
    assert list(rows) == [d(i) for i in range(8, 0, -1)]
    assert rows[d(1)].new == 6  # «second» is the same position, «unpublished» — the 2nd
    assert rows[d(2)].new == 1
    assert (rows[d(6)].applications, rows[d(7)].applications) == (1, 1)  # days in Minsk
    assert (rows[d(6)].goal, rows[d(7)].goal) == (3, 5)
    assert [rows[d(i)].expired for i in (5, 6, 7, 8)] == [0, 2, 1, 1]
    assert [rows[d(i)].hidden for i in (3, 4, 5)] == [0, 1, 0]  # days in Minsk


@pytest.mark.db
async def test_hidden_at(clean: AsyncSession) -> None:
    session = clean
    v = await _vacancies(session)
    plain, first = v["plain"], v["first"]
    await groups.share(session, plain, hidden=True)
    hidden_at = plain.group.hidden_at
    assert hidden_at is not None
    await groups.share(session, plain, hidden=True)  # hiding again keeps the moment
    assert plain.group.hidden_at == hidden_at
    # Linking keeps the moment of the hidden side; unlinking copies it.
    group = await groups.link(session, first.id, plain.id)
    assert (group.hidden, group.hidden_at) == (True, hidden_at)
    await groups.unlink(session, plain.id)
    await session.refresh(plain, ["group"])
    assert (plain.group.hidden, plain.group.hidden_at) == (True, hidden_at)
    await groups.share(session, plain, hidden=False)
    assert plain.group.hidden_at is None


@pytest.mark.db
async def test_daily_stats_keeps_past_days(clean: AsyncSession) -> None:
    session = clean
    v = await _vacancies(session)
    await stats.record_history(session, settings(5), d(1))
    await stats.record_history(session, settings(10), d(7))  # extended on the 7th
    expired = await stats.expired_positions(session, settings(10), d(1), d(20))
    # Expired on the 6th stay there; still open on the 7th get the new deadline.
    assert expired[d(6)] == {v["plain"].group_id, v["late"].group_id}
    assert expired[d(12)] == {v["unpublished"].group_id}
    assert expired[d(13)] == {v["first"].group_id}


# --- API ----------------------------------------------------------------------------------------

SETTINGS = """\
keywords: [python]
timezone: Europe/Minsk
applications:
  deadline_days: 5
  daily_goal: 2
sources:
  - {id: hh, platform: hh, name: hh.ru}
"""


@pytest.fixture
async def client(
    db: async_sessionmaker[AsyncSession], tmp_path: Path
) -> AsyncIterator[httpx.AsyncClient]:
    path = tmp_path / "settings.yaml"
    path.write_text(SETTINGS, encoding="utf-8")
    store = ConfigStore(path)

    async def session() -> AsyncIterator[AsyncSession]:
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_store] = lambda: store
    async with db.begin() as s:
        await sync_sources(s, store.settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        c.store = store  # type: ignore[attr-defined]
        yield c


async def _add(db: async_sessionmaker[AsyncSession], name: str, published: datetime) -> Vacancy:
    async with db.begin() as s:
        v = Vacancy(
            source_id="hh",
            external_id=name,
            title=name,
            published_at=published,
            first_published_at=published,
            last_published_at=published,
        )
        position_sync.new_vacancy(s, v)
        await position_sync.apply(s)
        return v


@pytest.mark.db
async def test_api_today_and_daily(client: httpx.AsyncClient, db) -> None:
    now = datetime.now(MINSK)
    today = now.date()
    old = await _add(db, "old", now - timedelta(days=5))  # its last day is today
    fresh = await _add(db, "fresh", now)
    async with db.begin() as s:
        s.add(_application(fresh, now))

    body = (await client.get("/api/stats/today")).json()
    assert body == {
        "day": today.isoformat(),
        "applications": 1,
        "goal": 2,
        "expiring": 1,
        "deadline_days": 5,
        "deadline_warn_days": 1,
        "timezone": "Europe/Minsk",
    }
    rows = (await client.get("/api/stats/daily")).json()
    assert len(rows) == 30 and rows[0]["day"] == today.isoformat()
    assert (rows[0]["new"], rows[0]["hidden"]) == (2, 0)

    feed = (await client.get("/api/vacancies", params={"expired_on": today.isoformat()})).json()
    assert [i["id"] for i in feed["items"]] == [old.id]
    yesterday = (today - timedelta(days=1)).isoformat()
    assert (await client.get("/api/vacancies", params={"expired_on": yesterday})).json()[
        "items"
    ] == []

    # Hidden today: in «Скрыто», not in «Истекло без отклика»; unhiding takes it back.
    assert (await client.patch(f"/api/vacancies/{old.id}", json={"hidden": True})).is_success
    (row,) = (await client.get("/api/stats/daily", params={"start": today.isoformat()})).json()
    assert (row["hidden"], row["expired"]) == (1, 0)
    assert (await client.patch(f"/api/vacancies/{old.id}", json={"hidden": False})).is_success
    (row,) = (await client.get("/api/stats/daily", params={"start": today.isoformat()})).json()
    assert (row["hidden"], row["expired"]) == (0, 1)


@pytest.mark.db
async def test_rewritten_deadline_unexpires_position(clean: AsyncSession) -> None:
    """Spec 014 §7.13: open by the new deadline — no longer expired."""
    session = clean
    await stats.record_history(session, settings(2), d(1))
    session.add(Source(id="hh", platform="hh", name="hh.ru"))
    position_sync.new_vacancy(
        session,
        Vacancy(
            source_id="hh",
            external_id="p",
            title="p",
            published_at=at(1),
            first_published_at=at(1),
            last_published_at=at(1),
            first_seen_at=at(1),
        ),
    )
    await position_sync.apply(session)
    before = await stats.expired_positions(session, settings(2), d(3), d(3))
    assert len(before[d(3)]) == 1
    # Without the rewrite the raised deadline leaves the past alone.
    await stats.record_history(session, settings(7), d(10))
    kept = await stats.expired_positions(session, settings(7), d(3), d(8))
    assert len(kept[d(3)]) == 1
    await stats.rewrite_deadline_history(session, settings(7))
    after = await stats.expired_positions(session, settings(7), d(3), d(8))
    assert after.get(d(3)) is None and len(after[d(8)]) == 1


@pytest.mark.db
async def test_api_settings_save_records_history(client: httpx.AsyncClient, db) -> None:
    await client.get("/api/stats/today")  # the first record
    current = (await client.get("/api/settings")).json()
    document = current["document"]
    document["applications"]["deadline_days"] = 7
    resp = await client.put(
        "/api/settings", json={"document": document, "version": current["version"]}
    )
    assert resp.status_code == 200
    async with db() as s:
        history = await _history(s)
    today = datetime.now(MINSK).date()
    assert ("deadline_days", MIN, 5) in history
    assert ("deadline_days", today, 7) in history
    # «Пересчитать прошлые дни»: one value for all time, the goal's history stays.
    current = (await client.get("/api/settings")).json()
    document = current["document"]
    document["applications"]["deadline_days"] = 9
    resp = await client.put(
        "/api/settings",
        json={"document": document, "version": current["version"], "recalculate_deadline": True},
    )
    assert resp.status_code == 200
    async with db() as s:
        history = await _history(s)
    assert [h for h in history if h[0] == "deadline_days"] == [("deadline_days", MIN, 9)]
    assert [h for h in history if h[0] == "daily_goal"]
    # A manual edit of the file is recorded on the next stats request.
    path = client.store.path  # type: ignore[attr-defined]
    path.write_text(path.read_text().replace("daily_goal: 2", "daily_goal: 4"))
    assert (await client.get("/api/stats/today")).json()["goal"] == 4
    async with db() as s:
        assert ("daily_goal", today, 4) in await _history(s)
