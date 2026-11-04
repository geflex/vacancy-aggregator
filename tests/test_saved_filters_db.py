"""Saved filter sets of the feed (spec 001 §8.2, B58)."""

import pytest
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.db


@pytest.fixture
async def client(db):
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import get_session

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_crud(client) -> None:
    r = await client.post(
        "/api/saved-filters",
        json={"name": " Python remote ", "query": "q=python&work_format=remote"},
    )
    assert r.status_code == 201, r.text
    created = r.json()
    assert (created["name"], created["query"]) == ("Python remote", "q=python&work_format=remote")

    r = await client.post(
        "/api/saved-filters", json={"name": "senior", "query": "seniority=senior"}
    )
    assert r.status_code == 201
    senior = r.json()

    # The name is unique, case-insensitively.
    r = await client.post("/api/saved-filters", json={"name": "python REMOTE", "query": "q=x"})
    assert r.status_code == 409
    r = await client.patch(f"/api/saved-filters/{senior['id']}", json={"name": "Python remote"})
    assert r.status_code == 409

    # Sorted by name, case-insensitively.
    names = [f["name"] for f in (await client.get("/api/saved-filters")).json()]
    assert names == ["Python remote", "senior"]

    # Overwrite and rename; keeping its own name is fine.
    r = await client.patch(
        f"/api/saved-filters/{created['id']}", json={"name": "python remote", "query": "q=go"}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["query"]) == ("python remote", "q=go")
    assert r.json()["updated_at"] >= created["updated_at"]

    r = await client.delete(f"/api/saved-filters/{created['id']}")
    assert r.status_code == 204
    assert [f["name"] for f in (await client.get("/api/saved-filters")).json()] == ["senior"]
    assert (await client.delete(f"/api/saved-filters/{created['id']}")).status_code == 404


async def test_validation(client) -> None:
    for body in (
        {"name": "  ", "query": "q=x"},
        {"name": "x", "query": ""},
        {"name": "", "query": "q"},
    ):
        r = await client.post("/api/saved-filters", json=body)
        assert r.status_code == 422, body
