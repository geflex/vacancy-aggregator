"""A vacancy's `place` on stored vacancies, the feed filter and the API (spec 022)."""

import shutil
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.places import PlaceStore

pytestmark = pytest.mark.db

SEED = Path(__file__).parents[1] / "config" / "places.yaml"
SETTINGS = parse_config(
    "keywords: [python]\nsources:\n  - {id: hh, platform: hh}\n", Path("settings.yaml")
).settings
# title -> platform metadata
ITEMS = {
    "Warsaw": {"location": ["Варшава, Польша"]},
    "Poland": {"location": ["Poland"]},
    "Krakow": {"location": ["Kraków"]},
    "Village": {"location": ["поселок совхоза Останкино"], "hh.country": "RU"},
    "Moscow": {"location": ["г Москва"], "hh.country": "RU"},
    "World": {"location": ["Remote, Worldwide"]},
    "Remote": {"location": ["Remote"]},
    "Mars": {"location": ["Марс"]},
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
        "vacancy_aggregator.extract",
        "vacancy_aggregator.api.routes.meta",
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
        for i, (title, md) in enumerate(ITEMS.items()):
            item = NormalizedVacancy(
                external_id=str(i), title=title, description_text="", metadata=md
            )
            await vacancies.upsert_vacancy(s, "hh", item, {})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        c.store = store  # type: ignore[attr-defined]
        yield c


async def _places(db) -> dict[str, tuple[list[str] | None, str | None]]:
    async with db() as s:
        return {
            v.title: (v.effective_metadata.get("place"), v.metadata_origin.get("place"))
            for v in await s.scalars(select(Vacancy))
        }


async def _ids(client, **params) -> list[str]:
    r = await client.get("/api/vacancies", params={"dedup": False, **params})
    assert r.status_code == 200, r.text
    return sorted(i["title"] for i in r.json()["items"])


async def _id(db, title: str) -> int:
    async with db() as s:
        return await s.scalar(select(Vacancy.id).where(Vacancy.title == title))


async def test_place_on_collection(client, db) -> None:
    """Criteria 1, 2 of spec 022 §6."""
    assert await _places(db) == {
        "Warsaw": (["Варшава"], "extracted"),
        "Poland": (["Польша"], "extracted"),
        "Krakow": (["Краков"], "extracted"),
        "Village": (["Россия"], "platform"),
        "Moscow": (["Москва"], "extracted"),
        "World": (["Весь мир"], "extracted"),
        "Remote": (None, None),
        "Mars": (None, None),
    }


async def test_manual_place_is_kept(client, db) -> None:
    """A manual place survives re-extraction; a manual location re-derives the place."""
    warsaw, mars = await _id(db, "Warsaw"), await _id(db, "Mars")
    r = await client.patch(
        f"/api/vacancies/{warsaw}/metadata", json={"set": {"place": ["Гданьск"]}}
    )
    assert r.status_code == 200 and r.json()["metadata"]["place"] == ["Гданьск"]
    r = await client.patch(
        f"/api/vacancies/{mars}/metadata", json={"set": {"location": ["Tbilisi"]}}
    )
    assert r.json()["metadata"]["place"] == ["Тбилиси"]
    async with db.begin() as s:
        await vacancies.reextract(s)
    places = await _places(db)
    assert places["Warsaw"][0] == ["Гданьск"] and places["Mars"][0] == ["Тбилиси"]
    r = await client.delete(f"/api/vacancies/{mars}/metadata/location")
    assert "place" not in r.json()["metadata"]


async def test_feed_filter_and_facet(client) -> None:
    """Criterion 3: a country with its cities, a city, «исключить», «не задано»."""
    assert await _ids(client, place="Польша") == ["Krakow", "Poland", "Warsaw"]
    assert await _ids(client, place="Варшава") == ["Warsaw"]
    assert await _ids(client, place=["Варшава", "Весь мир"]) == ["Warsaw", "World"]
    assert await _ids(client, place="Россия", exclude="place") == [
        "Krakow", "Mars", "Poland", "Remote", "Warsaw", "World",
    ]  # fmt: skip
    assert await _ids(client, missing="place") == ["Mars", "Remote"]
    assert await _ids(client, place="Польша", confirmed="place") == []  # all extracted
    facets = (await client.get("/api/metadata/facets")).json()["values"]["place"]
    assert facets[:2] == [["Польша", 3], ["Россия", 2]]
    assert ["Варшава", 1] in facets and ["Весь мир", 1] in facets
    fields = {f["name"]: f for f in (await client.get("/api/metadata/fields")).json()}
    assert fields["place"]["label"] == "Локация" and "Варшава" in fields["place"]["values"]
    assert fields["location"]["label"] == "Локация на площадке"


async def test_places_api(client, db) -> None:
    r = (await client.get("/api/places")).json()
    poland = next(c for c in r["countries"] if c["name"] == "Польша")
    assert (poland["code"], poland["vacancies"]) == ("PL", 3)
    assert {c["name"]: c["vacancies"] for c in poland["cities"]}["Варшава"] == 1
    assert "Remote" in r["ignore"] and r["errors"] == []
    unmatched = (await client.get("/api/places/unmatched")).json()
    assert unmatched == [
        {"text": "Марс", "vacancies": 1},
        {"text": "поселок совхоза Останкино", "vacancies": 1},
    ]

    # «Добавить городом в …»: the city's vacancies get it after re-extraction.
    version = r["version"]
    city = {
        "kind": "city",
        "name": "Останкино",
        "synonyms": ["совхоза Останкино"],
        "country": "Россия",
    }
    r = await client.post("/api/places", json={"place": city, "version": version})
    assert r.status_code == 200, r.text
    assert r.json()["stale"] == len(ITEMS)
    r = await client.post(
        "/api/places", json={"place": {"kind": "region", "name": "X"}, "version": version}
    )
    assert r.status_code == 409
    r = await client.post("/api/places/ignore", json={"text": "Марс"})
    assert "Марс" in r.json()["ignore"]
    r = await client.post(
        "/api/places", json={"place": {"kind": "city", "name": "Минск", "country": "Россия"}}
    )
    assert r.status_code == 422 and "уже есть" in str(r.json()["detail"]["errors"])
    await vacancies.reextract_stale(db, vacancies.current_registry, places=client.store.load)
    assert (await _places(db))["Village"] == (["Останкино"], "extracted")
    assert (await client.get("/api/places/unmatched")).json() == []

    # Renamed: the old name is a synonym, manual values follow (spec 022 §2.2).
    krakow = await _id(db, "Krakow")
    await client.patch(
        f"/api/vacancies/{krakow}/metadata", json={"set": {"place": ["Краков", "Весь мир"]}}
    )
    r = await client.put(
        "/api/places/Краков",
        json={"place": {"kind": "city", "name": "Krakow City", "synonyms": ["Kraków"]}},
    )
    assert r.status_code == 200, r.text
    assert client.store.load().canonical("Краков") == "Krakow City"
    async with db() as s:
        v = await s.get_one(Vacancy, krakow)
        assert v.manual_metadata["place"] == ["Krakow City", "Весь мир"]
    r = await client.post("/api/places/Krakow City/synonyms", json={"synonym": "Krakau"})
    assert client.store.load().canonical("Krakau") == "Krakow City"
    r = await client.put("/api/places/Польша", json={"place": {"kind": "region", "name": "Польша"}})
    assert r.status_code == 422
    r = await client.delete("/api/places/Krakow City")
    assert r.status_code == 200 and client.store.load().node("Krakow City") is None
    assert (await client.delete("/api/places/nope")).status_code == 404
