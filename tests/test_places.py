"""The places registry and a vacancy's `place` (spec 022)."""

import shutil
from pathlib import Path

import pytest

from vacancy_aggregator.domain.merge import Member, merge
from vacancy_aggregator.domain.vacancies import apply_place
from vacancy_aggregator.places import (
    City,
    Country,
    PlaceStore,
    Region,
    derive_place,
    parse_places,
)
from vacancy_aggregator.skills import RegistryError

SEED = Path(__file__).parents[1] / "config" / "places.yaml"

SMALL = {
    "countries": [
        {
            "name": "Польша",
            "code": "PL",
            "synonyms": ["Poland"],
            "cities": [{"name": "Варшава", "synonyms": ["Warsaw"]}, "Краков"],
        },
        {"name": "Россия", "code": "RU", "synonyms": ["Russia"], "cities": ["Москва"]},
    ],
    "regions": [{"name": "Весь мир", "synonyms": ["Worldwide"]}],
    "ignore": ["Remote"],
}


def member(id_: int, platform: dict) -> Member:
    return Member(id_, platform, {}, dict.fromkeys(platform, "extracted"))


@pytest.fixture(scope="module")
def seed():
    return PlaceStore(SEED).load()


def test_parse_and_find() -> None:
    places = parse_places(SMALL)
    assert places.names == ["Польша", "Варшава", "Краков", "Россия", "Москва", "Весь мир"]
    assert places.find("Warsaw or Moscow, Poland") == ["Варшава", "Польша"]
    assert places.node("варшава").country == "Польша"
    assert places.by_code("pl") == "Польша" and places.canonical("RU") == "Россия"
    assert places.reduce(["Польша", "Варшава", "Польша", "Атлантида"]) == ["Варшава", "Атлантида"]
    assert places.expand("Польша") == ["Польша", "Варшава", "Краков"]
    assert places.expand("Варшава") == ["Варшава"] and places.expand("Марс") == ["Марс"]
    assert places.is_ignored("Remote") and places.is_ignored(" remote, ")
    assert not places.is_ignored("Remote, Марс") and not places.is_ignored("Марс")


@pytest.mark.parametrize(
    "data, error",
    [
        ({"countries": [{"name": "A", "cities": ["A"]}]}, "уже есть"),
        ({"countries": [{"name": "A", "synonyms": ["x"]}, {"name": "B", "synonyms": ["X"]}]},
         "«X» уже занят"),
        ({"countries": [{"name": "A", "code": "pl"}]}, "code"),
        ({"countries": [{"name": "A", "code": "PL"}, {"name": "B", "code": "PL"}]}, "код PL"),
        ({"countries": [{"name": "A", "cities": [{"name": "B", "x": 1}]}]}, "неизвестный ключ x"),
        ({"regions": [{"name": "R", "synonyms": ["/(/"]}]}, "невалидная регулярка"),
        ({"countries": [{"name": "A"}], "ignore": ["a"]}, "это имя места"),
        ({"places": []}, "неизвестный ключ places"),
    ],
)  # fmt: skip
def test_validation(data, error: str) -> None:
    with pytest.raises(RegistryError) as exc:
        parse_places(data)
    assert any(error in e for e in exc.value.errors), exc.value.errors


@pytest.mark.parametrize(
    "location, place",
    [
        ("Варшава, Польша", ["Варшава"]),
        ("Warsaw", ["Варшава"]),
        ("Warszawa (Mazowieckie)", ["Варшава"]),
        ("Poland", ["Польша"]),
        ("Remote, Польша", ["Польша"]),
        ("Kyiv, Lviv, Warsaw", ["Киев", "Львов", "Варшава"]),
        ("Remote, Worldwide", ["Весь мир"]),
        ("Весь мир", ["Весь мир"]),
        ("г Москва", ["Москва"]),
        ("Москва (м. Кутузовская)", ["Москва"]),
        ("Москва, Россия", ["Москва"]),
        ("Лимассол (Кипр)", ["Лимассол"]),
        ("London, England, GBR", ["Лондон"]),
        ("Remote, United States, Remote", ["США"]),
        ("Сан-Франциско, США", ["Сан-Франциско"]),
        ("Russia", ["Россия"]),
        ("Remote", []),
    ],
)
def test_seed_locations(seed, location: str, place: list[str]) -> None:
    """Real values of `location` from the platforms (spec 022 §1, §6 p.1)."""
    assert derive_place([location], [], seed).place == place


def test_seed_is_case_sensitive_for_codes(seed) -> None:
    """`US`, `UK`, `UA` only in capitals: «join us» is not the USA."""
    assert seed.find("Join us in London") == ["Лондон"]
    assert seed.find("Remote US") == ["США"]


def test_derive_platform_country(seed) -> None:
    """hh gives the country's code (spec 022 §3.1 p.2, §6 p.2)."""
    unknown = derive_place(["поселок совхоза Останкино"], ["RU"], seed)
    assert (unknown.place, unknown.origin) == (["Россия"], "platform")
    assert unknown.unmatched == ["поселок совхоза Останкино"]
    moscow = derive_place(["Москва"], ["RU"], seed)
    assert (moscow.place, moscow.origin) == (["Москва"], "extracted")
    assert derive_place([], ["XX"], seed).unmatched == ["XX"]
    assert derive_place(["Remote"], [], seed).unmatched == []


def test_apply_place_uses_the_manual_location(seed) -> None:
    metadata = {"location": ["Минск"], "place": ["stale"]}
    origin = {"location": "platform", "place": "extracted"}
    apply_place(metadata, origin, {"location": ["Варшава"]}, seed)
    assert metadata["place"] == ["Варшава"] and origin["place"] == "extracted"
    apply_place(metadata, origin, {"location": None}, seed)
    assert "place" not in metadata and "place" not in origin


def test_merge_keeps_the_most_specific(monkeypatch) -> None:
    """`[Польша]` and `[Варшава]` → `[Варшава]`, «объединено» (spec 022 §3.4)."""
    places = parse_places(SMALL)
    monkeypatch.setattr("vacancy_aggregator.domain.merge.current_places", lambda: places)
    m = merge([member(1, {"place": ["Польша"]}), member(2, {"place": ["Варшава"]})], 1)
    assert m.metadata["place"] == ["Варшава"] and m.fields["place"].status == "union"
    same = merge([member(1, {"place": ["Варшава"]}), member(2, {"place": ["Варшава"]})], 1)
    assert same.fields["place"].status == "same"


def test_seed_covers_the_extractor(seed) -> None:
    """The dictionary that moved from `extract/rules.py` (spec 022 §3.2)."""
    text = "Офис в Москве и Минске, можно из Казахстана, Грузии, Кипра или из Европы"
    assert seed.find(text) == ["Москва", "Минск", "Казахстан", "Грузия", "Кипр", "Европа"]


def test_store_edits(tmp_path: Path) -> None:
    path = tmp_path / "places.yaml"
    shutil.copy(SEED, path)
    store = PlaceStore(path)
    before = store.load()
    store.add(City("Щецин", ("Szczecin",)), "Польша")
    store.add(Country("Монголия", "MN", ("Mongolia",)))
    store.add(Region("Азия", ("Asia",)))
    store.add_synonym("Краков", "Krakau")
    store.add_synonym("Монголия", "Монгол Улс")
    store.add_ignore("Удалёнка")
    places = store.load()
    assert places.node(places.canonical("Szczecin")).country == "Польша"
    assert places.by_code("MN") == "Монголия" and places.node("Азия").kind == "region"
    assert places.canonical("Krakau") == "Краков" and places.canonical("Монгол Улс") == "Монголия"
    assert places.is_ignored("Удалёнка")
    text = path.read_text()
    assert text.startswith("# Реестр мест") and "{name: Щецин, synonyms: [Szczecin]}" in text

    # Renamed: the old name becomes a synonym; a city moves to another country.
    store.update_node("Щецин", City("Шецин", ("Szczecin",)), "Россия")
    places = store.load()
    assert places.canonical("Щецин") == "Шецин" and places.node("Шецин").country == "Россия"
    store.update_node("Монголия", Country("Монголия", None, ("Mongolia",)))
    assert store.load().by_code("MN") is None
    store.delete_node("Шецин")
    store.delete_node("Азия")
    assert store.load().node("Шецин") is None and store.load().node("Азия") is None
    assert len(store.load().places) == len(before.places) + 1  # + Монголия


def test_store_keeps_the_registry_on_errors(tmp_path: Path) -> None:
    path = tmp_path / "places.yaml"
    path.write_text("countries:\n  - name: A\n")
    store = PlaceStore(path)
    assert store.load().names == ["A"]
    path.write_text("countries:\n  - name: A\n  - name: a\n")
    assert store.load().names == ["A"] and store.errors
    with pytest.raises(RegistryError):
        store.add(Region("R"))
