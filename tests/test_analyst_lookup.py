"""Spec 025 §4.2: lookups in the dictionaries — matching and building, without a database."""

from vacancy_aggregator.analyst.lookup import (
    SPECS,
    Found,
    Item,
    Registries,
    describe_found,
    matches,
    search,
)
from vacancy_aggregator.analyst.sandbox import Result
from vacancy_aggregator.places.registry import City, Country, PlaceRegistry, Region
from vacancy_aggregator.skills.registry import Registry, SkillEntry
from vacancy_aggregator.specializations.registry import (
    SpecializationEntry,
    SpecializationRegistry,
)

PLACES = PlaceRegistry(
    [
        Country(
            "Россия",
            "RU",
            ("/(?i)\\bросси\\w*|\\brussia\\b/",),
            (City("Москва", ("/(?i)\\bмоскв\\w*|\\bmoscow\\b|\\bмск\\b/",)), City("Казань")),
        ),
        Country("Польша", "PL", ("Poland",), (City("Варшава", ("Warsaw",)),)),
    ],
    [Region("Европа", ("Europe",))],
)
REG = Registries(
    skills=Registry([SkillEntry("PostgreSQL", ("Postgres", "/(?i)\\bpg\\b/"))]),
    places=PLACES,
    specializations=SpecializationRegistry(
        [SpecializationEntry("Backend", ("бэкенд",), ("server",))]
    ),
)


def result(*rows: list[object]) -> Result:
    return Result(columns=[], rows=[list(r) for r in rows], truncated=False)


def test_matches() -> None:
    names = ("Москва", "/(?i)\\bмоскв\\w*|\\bmoscow\\b|\\bмск\\b/")
    assert matches("москва", names) and matches("МОСК", names)  # a substring, any case
    assert matches("Moscow", names) and matches("мск", names)  # the regex synonym, on the query
    assert not matches("Казань", names)
    assert matches("", names)  # empty: everything
    assert matches("(", ("x(y",))  # the query is never a regex
    assert not matches("x", ("/([/",))  # a broken registry regex is skipped


def test_search_order_and_limit() -> None:
    items = [
        Item(["Go", 5], ("Go",), 5),
        Item(["Golang tools", 50], ("Golang tools",), 50),
        Item(["Django", 9], ("Django",), 9),
    ]
    found = search(["skill", "vacancies"], items, "go", limit=2)
    # the exact name first, then by vacancies; Django matches too ("dj-ango")
    assert found.rows == [["Go", 5], ["Golang tools", 50]] and found.total == 3
    assert search(["skill", "vacancies"], items, "", limit=5).rows[0] == ["Golang tools", 50]


def test_places() -> None:
    own = result(["Москва", 7], ["Россия", 2], ["Варшава", 3], ["Европа", 4], ["Атлантида", 1])
    by_country = result(["Россия", 9], ["Польша", 3])
    items = SPECS["places"].build([own, by_country], REG)
    rows = {i.row[0]: i.row for i in items}
    assert rows["Москва"] == ["Москва", "city", "Россия", 7, None]
    assert rows["Россия"] == ["Россия", "country", "Россия", 2, 9]
    # a country without vacancies of its own, but with its cities'
    assert rows["Польша"] == ["Польша", "country", "Польша", 0, 3]
    assert rows["Европа"] == ["Европа", "region", None, 4, None]
    assert rows["Атлантида"] == ["Атлантида", None, None, 1, None]  # no longer in the registry
    assert "Казань" not in rows  # nothing there
    found = search(SPECS["places"].columns, items, "moscow", 10)
    assert [r[0] for r in found.rows] == ["Москва"]
    assert [r[0] for r in search(SPECS["places"].columns, items, "poland", 10).rows] == ["Польша"]


def test_skills_and_specializations_by_synonyms() -> None:
    skills = SPECS["skills"].build([result(["PostgreSQL", 4], ["Kafka", 2])], REG)
    columns = SPECS["skills"].columns
    assert search(columns, skills, "postgres", 10).rows == [["PostgreSQL", 4]]
    assert search(columns, skills, "pg", 10).rows == [["PostgreSQL", 4]]
    assert search(columns, skills, "kaf", 10).rows == [["Kafka", 2]]  # not in the registry
    specs = SPECS["specializations"].build([result(["Backend", 3])], REG)
    columns = SPECS["specializations"].columns
    assert search(columns, specs, "бэкенд", 10).total == 1
    assert search(columns, specs, "server", 10).total == 1  # a fallback synonym


def test_companies() -> None:
    spellings = result([1, "Яндекс", 5], [1, "Yandex LLC", 2], [None, "Acme", 1], [None, "ACME", 1])
    items = SPECS["companies"].build([spellings, result([1, "Яндекс"])], REG)
    rows = sorted(i.row for i in items if i.row[0] is not None)
    assert rows == [[1, "Яндекс", "Yandex LLC", 7]]
    columns = SPECS["companies"].columns
    assert search(columns, items, "yandex", 10).rows == [[1, "Яндекс", "Yandex LLC", 7]]
    # spellings without a registry company: one item per spelling up to case
    acme = search(columns, items, "acme", 10)
    assert acme.total == 1 and acme.rows[0][3] == 2


def test_platform_fields() -> None:
    fields = result(["hh.experience", 10, 3], ["tg.channel", 4, 2])
    top = result(["hh.experience", "3–6 лет", 6], ["hh.experience", "1–3 года", 4])
    items = SPECS["platform_fields"].build([fields, top], REG)
    found = search(SPECS["platform_fields"].columns, items, "hh.", 10)
    assert found.rows == [["hh.experience", 10, 3, "3–6 лет (6); 1–3 года (4)"]]


def test_describe_found() -> None:
    text = describe_found("places", "мск", Found(["place", "vacancies"], [["Москва", 7]], 3))
    assert text.splitlines() == [
        "places, «мск»: найдено 3, показаны первые 1.",
        "place | vacancies",
        "Москва | 7",
    ]
    empty = describe_found("tags", "", Found(["tag", "vacancies"], [], 0))
    assert "без запроса" in empty and "ничего не найдено" in empty


def test_sources_by_id_and_name() -> None:
    rows = result(
        ["tg-python-job", "telegram", "Python Job", True, 53], ["hh", "hh", "hh.ru", False, 0]
    )
    items = SPECS["sources"].build([rows], REG)
    columns = SPECS["sources"].columns
    assert search(columns, items, "python job", 10).rows[0][0] == "tg-python-job"
    assert search(columns, items, "tg-python", 10).total == 1  # by id
    assert search(columns, items, "hh.ru", 10).rows == [["hh", "hh", "hh.ru", False, 0]]
