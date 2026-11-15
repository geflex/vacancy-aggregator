"""Spec 028 §4–5: revisions in the API — the list, the card's summary, the feed filter, stats."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from test_api import client, ids, vid  # noqa: F401 — the fixture

from vacancy_aggregator.db.models import Vacancy, VacancyRevision

pytestmark = pytest.mark.db


def revision(vacancy_id: int, at: datetime, **changes) -> VacancyRevision:
    edited = bool(changes.keys() - {"is_archived", "published_at"})
    return VacancyRevision(
        vacancy_id=vacancy_id, changed_at=at, kind="collect", edited=edited,
        changes={k: {"old": old, "new": new} for k, (old, new) in changes.items()},
    )  # fmt: skip


async def test_revisions_in_the_card_feed_and_stats(client, db) -> None:  # noqa: F811
    edited_id = await vid(client, "Senior Python Developer", "hh")
    closed_id = await vid(client, "Java разработчик", "hh")
    now = datetime.now(UTC).replace(microsecond=0)
    # Both edits fall on today of the stats' time zone (spec 014 §2), also just after midnight:
    # an hour apart unless today is younger than that.
    tz = ZoneInfo((await client.get("/api/settings")).json()["effective"]["timezone"])
    midnight = now.astimezone(tz).replace(hour=0, minute=0, second=0).astimezone(UTC)
    step = min(timedelta(hours=1), timedelta(seconds=max(1, (now - midnight).seconds // 3)))
    async with db.begin() as s:
        s.add_all(
            [
                revision(edited_id, now - 2 * step, **{"meta.salary_from": (3000, 3500)}),
                revision(edited_id, now - step, title=("Python Dev", "Senior")),
                revision(closed_id, now - step, is_archived=(False, True)),
            ]
        )

    r = await client.get(f"/api/vacancies/{edited_id}/revisions")
    assert r.status_code == 200
    first, second = r.json()
    assert first["changes"] == {"title": {"old": "Python Dev", "new": "Senior"}}
    assert second["changes"]["meta.salary_from"] == {"old": 3000, "new": 3500}
    assert (await client.get("/api/vacancies/999999/revisions")).status_code == 404

    card = (await client.get(f"/api/vacancies/{edited_id}")).json()
    assert card["revisions_count"] == 2
    assert datetime.fromisoformat(card["edited_at"]) == now - step
    closed = (await client.get(f"/api/vacancies/{closed_id}")).json()
    assert (closed["revisions_count"], closed["edited_at"]) == (1, None)  # closing: no edit

    assert await ids(client, edited="true") == ["Senior Python Developer@hh"]
    assert len(await ids(client)) > 1

    rows = (await client.get("/api/stats/daily")).json()
    today = rows[0]
    async with db() as s:
        groups = set(await s.scalars(select(Vacancy.group_id).where(Vacancy.id == edited_id)))
    assert len(groups) == 1 and today["edited"] == 1  # two edits of one position: one
    assert all(r["edited"] == 0 for r in rows[1:])
