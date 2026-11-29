"""The decisions queue API (spec 054 §5): filters, the card, PATCH and bulk applying."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.api.deps import get_resumes, get_session, get_store
from vacancy_aggregator.chat import threads
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.models import (
    FeedReviewAction,
    FeedReviewItem,
    FeedReviewRun,
    Source,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain.applications import ResumeStore

pytestmark = pytest.mark.db

SETTINGS = """\
keywords: [python]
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
    app.dependency_overrides[get_resumes] = lambda: ResumeStore(tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        yield http


async def _seed(db: async_sessionmaker[AsyncSession]) -> tuple[int, int, int]:
    async with db.begin() as session:
        from vacancy_aggregator.domain import position_sync

        session.add(Source(id="hh", platform="hh", name="hh.ru"))
        vacancy = Vacancy(
            source_id="hh",
            external_id="1",
            title="Python developer",
            description_text="Python backend",
            url="https://hh.ru/vacancy/1",
            source_metadata={},
            published_at=datetime(2026, 11, 1, tzinfo=UTC),
            first_published_at=datetime(2026, 11, 1, tzinfo=UTC),
            last_published_at=datetime(2026, 11, 2, tzinfo=UTC),
        )
        position_sync.new_vacancy(session, vacancy)
        await session.flush()
        group_id = vacancy.group_id
        thread = await threads.create(session, None)
        run = FeedReviewRun(thread_id=thread.id, command_id="feed-review", status="done")
        session.add(run)
        await session.flush()
        item = FeedReviewItem(
            run_id=run.id,
            position_id=group_id,
            target_vacancy_id=vacancy.id,
            snapshot={
                "title": "Python developer",
                "company": "Acme",
                "target": {"platform": "hh", "title": "Python developer"},
            },
            state="decided",
        )
        session.add(item)
        await session.flush()
        hide = FeedReviewAction(
            run_id=run.id,
            item_id=item.id,
            kind="hide",
            payload={"hide_reasons": ["stack"]},
            status="pending",
        )
        session.add(hide)
        await session.flush()
        return item.id, hide.id, run.id


async def test_reviews_list_and_patch(client, db) -> None:
    item_id, hide_id, run_id = await _seed(db)
    response = await client.get("/api/reviews", params={"status": "awaiting"})
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["active_runs"] == []
    item = data["items"][0]
    assert item["id"] == item_id
    assert item["outcome"] == "awaiting"
    assert item["decision_kind"] == "hide"
    assert item["run"]["id"] == run_id
    assert item["vacancy"]["title"] == "Python developer"
    assert data["facets"]["status"]["awaiting"] == 1
    assert data["facets"]["pending"]["hide"] == 1

    patched = await client.patch(f"/api/reviews/items/{item_id}", json={"note": "не тот стек"})
    assert patched.status_code == 200
    actions = patched.json()["actions"]
    note = [a for a in actions if a["kind"] == "note"]
    assert note and note[0]["payload"]["note"] == "не тот стек"

    applied = await client.post("/api/reviews/apply", json={"action_ids": [hide_id, note[0]["id"]]})
    assert applied.status_code == 200
    assert {r["status"] for r in applied.json()["results"]} == {"applied"}

    applied_list = await client.get("/api/reviews", params={"status": "applied"})
    assert applied_list.json()["total"] == 1


async def test_reviews_validation_and_404(client, db) -> None:
    awaiting = await client.get("/api/reviews", params={"status": "bogus"})
    assert awaiting.status_code == 422
    missing = await client.patch("/api/reviews/items/999", json={"note": "x"})
    assert missing.status_code == 404


async def test_reviews_bulk_reject_closes_empty_items(client, db) -> None:
    item_id, _hide_id, _ = await _seed(db)
    async with db.begin() as session:
        # A second item without actions: «Отклонить отфильтрованные» closes it with «Пропустить».
        run = (await session.scalars(select(FeedReviewRun))).first()
        assert run is not None
        item = await session.get(FeedReviewItem, item_id)
        assert item is not None
        group = VacancyGroup(merged={"company": "Empty"}, resolutions={})
        session.add(group)
        await session.flush()
        session.add(
            FeedReviewItem(
                run_id=run.id,
                position_id=group.id,
                snapshot={"title": "Без действий"},
                state="decided",
            )
        )
    rejected = await client.post(
        "/api/reviews/reject", json={"filters": {"status": "all", "decision": "any"}}
    )
    assert rejected.status_code == 200
    data = (await client.get("/api/reviews", params={"status": "all"})).json()
    assert data["total"] == 2
    assert {row["outcome"] for row in data["items"]} == {"rejected", "skipped"}
