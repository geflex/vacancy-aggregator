"""`remote_country` on stored vacancies, its backfill, the feed filter and the facet (spec 043)."""

import shutil
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import position_sync, vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.places import PlaceStore

pytestmark = pytest.mark.db

SEED = Path(__file__).parents[1] / "config" / "places.yaml"
SETTINGS = parse_config(
    """
keywords: [python]
sources:
  - {id: hirehi, platform: hirehi}
  - {id: hirify, platform: hirify}
  - {id: hh, platform: hh}
  - {id: talanto, platform: talanto}
  - {id: rvc, platform: rvc}
  - {id: getmatch, platform: getmatch}
""",
    Path("settings.yaml"),
).settings

# title -> (source, platform metadata, raw)
ITEMS: dict[str, tuple[str, dict, dict | None]] = {
    "Hirehi RF": (
        "hirehi",
        {"hirehi.country": "Россия", "work_format": ["remote"], "location": ["Россия"]},
        {"props": {"формат": "удалённо по РФ"}},
    ),
    "Hirehi plain": (
        "hirehi",
        {"hirehi.country": "Россия", "work_format": ["remote"], "location": ["Россия"]},
        {"props": {"формат": "удалённо"}},
    ),
    "Hirify global": (
        "hirify",
        {"hirify.work_format": "remote (Global)", "work_format": ["remote"]},
        None,
    ),
    "Hirify CIS": (
        "hirify",
        {"hirify.work_format": "remote (только CIS)", "work_format": ["remote"]},
        None,
    ),
    "HH Moscow": (
        "hh",
        {"hh.country": "RU", "work_format": ["remote"], "location": ["Москва"]},
        {"work_formats": "удалённо"},
    ),
    "Office RF": (
        "hirehi",
        {"hirehi.country": "Россия", "work_format": ["office"], "location": ["Россия"]},
        {"props": {"формат": "офис Москва"}},
    ),
    "Talanto US": (
        "talanto",
        {
            "talanto.meta": "Удалённо · Senior · Remote, США",
            "work_format": ["remote"],
            "location": ["Remote, США"],
        },
        {"meta": "Удалённо · Senior · Remote, США"},
    ),
    "RVC world": (
        "rvc",
        {"rvc.work_arrangement": "Worldwide Remote", "work_format": ["remote"]},
        None,
    ),
    "Getmatch world": (
        "getmatch",
        {"getmatch.industry": "IT", "work_format": ["remote"], "location": ["Весь мир"]},
        None,
    ),
}


@pytest.fixture
async def client(db, tmp_path, monkeypatch):
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import get_place_store, get_session

    path = tmp_path / "places.yaml"
    shutil.copy(SEED, path)
    store = PlaceStore(path)
    for module in (
        "vacancy_aggregator.domain.vacancies",
        "vacancy_aggregator.domain.feed",
        "vacancy_aggregator.domain.merge",
        "vacancy_aggregator.domain.facets",
    ):
        monkeypatch.setattr(f"{module}.current_places", store.load)
    monkeypatch.setattr("vacancy_aggregator.api.routes.meta._CACHE", {})

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_place_store] = lambda: store
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        for i, (title, (source, metadata, raw)) in enumerate(ITEMS.items()):
            item = NormalizedVacancy(
                external_id=str(i), title=title, description_text="", metadata=metadata, raw=raw
            )
            await vacancies.upsert_vacancy(s, source, item)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        c.store = store  # type: ignore[attr-defined]
        yield c


async def _remote(db) -> dict[str, tuple[list[str] | None, str | None]]:
    async with db() as s:
        return {
            v.title: (
                v.effective_metadata.get("remote_country"),
                v.metadata_origin.get("remote_country"),
            )
            for v in await s.scalars(select(Vacancy))
        }


async def _ids(client, **params) -> list[str]:
    r = await client.get("/api/vacancies", params={"dedup": False, **params})
    assert r.status_code == 200, r.text
    return sorted(i["title"] for i in r.json()["items"])


async def test_field_on_collection(client, db) -> None:
    """Criteria 1–4: explicit platform data only; the vacancy's country is not the remote one."""
    assert await _remote(db) == {
        "Hirehi RF": (["Россия"], "platform"),
        "Hirehi plain": (None, None),
        "Hirify global": (["Весь мир"], "platform"),
        "Hirify CIS": (["СНГ"], "platform"),
        "HH Moscow": (None, None),
        "Office RF": (None, None),
        "Talanto US": (["США"], "platform"),
        "RVC world": (["Весь мир"], "platform"),
        "Getmatch world": (["Весь мир"], "platform"),
    }


async def test_filter_facet_and_missing(client) -> None:
    """Criterion 5: the country finds remote vacancies, not office ones; «не задано» is hh."""
    assert await _ids(client, remote_country="Россия") == ["Hirehi RF"]
    assert await _ids(client, remote_country="Весь мир") == [
        "Getmatch world",
        "Hirify global",
        "RVC world",
    ]
    assert await _ids(client, remote_country="СНГ") == ["Hirify CIS"]
    assert await _ids(client, missing="remote_country") == [
        "HH Moscow",
        "Hirehi plain",
        "Office RF",
    ]
    assert await _ids(client, remote_country="Россия", exclude="remote_country") == [
        "Getmatch world",
        "HH Moscow",
        "Hirehi plain",
        "Hirify CIS",
        "Hirify global",
        "Office RF",
        "RVC world",
        "Talanto US",
    ]
    facets = (await client.get("/api/metadata/facets")).json()["values"]
    assert dict(map(tuple, facets["remote_country"])) == {
        "Весь мир": 3,
        "Россия": 1,
        "СНГ": 1,
        "США": 1,
    }


async def test_backfill_on_reextract_and_manual_override(client, db) -> None:
    """Criteria 1, 6, 8: the old vacancy gets the field; a manual value is never overwritten."""
    async with db.begin() as s:
        vacancy = await s.scalar(select(Vacancy).where(Vacancy.title == "Hirehi RF"))
        vacancy.source_metadata = {
            k: v for k, v in vacancy.source_metadata.items() if k != "remote_country"
        }
        vacancy.metadata_origin = {
            k: v for k, v in vacancy.metadata_origin.items() if k != "remote_country"
        }
        vacancy.skills_version = None
        position_sync.touch(s, vacancy)
        await position_sync.apply(s)
    async with db.begin() as s:
        await vacancies.reextract(s)
    assert (await _remote(db))["Hirehi RF"] == (["Россия"], "platform")

    async with db.begin() as s:
        vacancy = await s.scalar(select(Vacancy).where(Vacancy.title == "Hirehi RF"))
        vacancy_id = vacancy.id
    r = await client.patch(
        f"/api/vacancies/{vacancy_id}/metadata", json={"set": {"remote_country": ["Весь мир"]}}
    )
    assert r.status_code == 200 and r.json()["metadata"]["remote_country"] == ["Весь мир"]
    async with db.begin() as s:
        await vacancies.reextract(s)
    async with db() as s:
        vacancy = await s.get(Vacancy, vacancy_id)
        assert vacancy.source_metadata["remote_country"] == ["Россия"]
        assert vacancy.manual_metadata["remote_country"] == ["Весь мир"]
    r = await client.delete(f"/api/vacancies/{vacancy_id}/metadata/remote_country")
    assert r.json()["metadata"]["remote_country"] == ["Россия"]
