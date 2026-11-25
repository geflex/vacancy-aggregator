"""Spec 049: the sidebar endpoints."""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.api.deps import get_session, get_store
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.models import Run
from vacancy_aggregator.domain.sources import sync_sources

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
    async with db.begin() as s:
        await sync_sources(s, store.settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def test_nothing_is_running(client) -> None:
    r = await client.get("/api/tasks/active")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "runs": {"count": 0, "items": []},
        "tasks": {"count": 0, "items": []},
    }


async def test_runs_and_tasks_stay_apart(client, db) -> None:
    async with db.begin() as s:
        s.add(
            Run(
                source_id="hh",
                batch_id=uuid.uuid4(),
                trigger="manual",
                status="running",
            )
        )

    r = await client.get("/api/tasks/active")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["runs"]["count"] == 1
    assert data["tasks"]["count"] == 0
    assert data["runs"]["items"][0]["title"] == "hh.ru"
    assert data["runs"]["items"][0]["href"] == "/runs?source_id=hh"
