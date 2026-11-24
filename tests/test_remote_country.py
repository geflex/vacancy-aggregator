"""The geography of remote work: platform parsers and canonical names (spec 043)."""

import pytest

from vacancy_aggregator.domain.merge import Member, merge
from vacancy_aggregator.domain.remote_country import (
    apply_remote_country,
    canonical,
    remote_values,
)
from vacancy_aggregator.places import parse_places

PLACES = parse_places(
    {
        "countries": [
            {
                "name": "Россия",
                "code": "RU",
                "synonyms": ["Russia", "Russian Federation", "/(?i)\\bрф\\b/"],
            },
            {"name": "США", "code": "US", "synonyms": ["USA", "United States of America"]},
            {"name": "Польша", "code": "PL", "synonyms": ["Poland"], "cities": ["Варшава"]},
            {
                "name": "Испания",
                "code": "ES",
                "synonyms": ["Spain"],
                "cities": [{"name": "Барселона", "synonyms": ["Barcelona"]}],
            },
            {"name": "Германия", "code": "DE", "synonyms": ["Germany"]},
            {"name": "Италия", "code": "IT", "synonyms": ["Italy"]},
            {"name": "Великобритания", "code": "GB", "synonyms": ["UK"]},
        ],
        "regions": [
            {"name": "Весь мир", "synonyms": ["Worldwide", "Anywhere in the World"]},
            {"name": "Европа", "synonyms": ["Europe", "EU"]},
            {"name": "СНГ", "synonyms": ["CIS"]},
            {"name": "Латинская Америка", "synonyms": ["Latin America"]},
        ],
    }
)


def values(metadata, raw=None):
    return remote_values(metadata, raw, PLACES)


def test_hirehi_takes_the_geography_from_the_format() -> None:
    """Criterion 1: vacancy 7178, `удалённо по РФ` -> Россия; plain `удалённо` says nothing."""
    raw = {"props": {"формат": "удалённо по РФ"}}
    assert values({"hirehi.country": "Россия", "work_format": ["remote"]}, raw) == ["РФ"]
    assert (
        values(
            {"hirehi.country": "Россия", "work_format": ["remote"]},
            {"props": {"формат": "удалённо"}},
        )
        == []
    )
    assert values({"hirehi.country": "Россия", "work_format": ["remote"]}, {}) == []


@pytest.mark.parametrize(
    "format_, expected",
    [
        ("remote (Global)", ["Весь мир"]),
        ("remote (Global)/hybrid/onsite", ["Весь мир"]),
        ("remote (только CIS)/hybrid", ["CIS"]),
        ("remote (только Russia)", ["Russia"]),
        ("remote (только Europe)", ["Europe"]),
        ("remote (только USA)", ["USA"]),
        ("remote (только Brazil/Colombia/Mexico)", ["Brazil", "Colombia", "Mexico"]),
        ("remote", []),
        ("hybrid/onsite", []),
    ],
)
def test_hirify_parses_the_parentheses(format_: str, expected: list[str]) -> None:
    """Criterion 2: Global and CIS are different from a country and from an unset field."""
    metadata = {"hirify.work_format": format_, "work_format": ["remote"]}
    assert values(metadata) == expected


def test_hirify_falls_back_to_raw_fields() -> None:
    raw = {"fields": {"Формат работы": "remote (только CIS)"}}
    assert values({"hirify.grades": ["senior"]}, raw) == ["CIS"]


def test_rvc_worldwide_and_in_country() -> None:
    """Criterion 4: worldwide is explicit; in-country takes the vacancy's country."""
    worldwide = {"rvc.work_arrangement": "Worldwide Remote", "work_format": ["remote"]}
    assert values(worldwide) == ["Весь мир"]
    in_country = {
        "rvc.work_arrangement": "Remote In-Country",
        "work_format": ["remote"],
        "location": ["United States of America"],
    }
    assert values(in_country) == ["США"]
    assert values({"rvc.work_arrangement": "FULLY_REMOTE", "work_format": ["remote"]}) == []
    assert values({"rvc.work_arrangement": "HYBRID", "work_format": ["hybrid"]}) == []


def test_talanto_remote_geography() -> None:
    """Criterion 4: the `where` of a remote talanto vacancy is the remote geography."""

    def talanto(*location):
        return values({"talanto.meta": "…", "work_format": ["remote"], "location": list(location)})

    assert talanto("Remote, США") == ["США"]
    assert talanto("Europe") == ["Европа"]
    assert talanto("Barcelona or Remote") == ["Испания"]
    assert talanto("Remote - UK") == ["Великобритания"]
    assert talanto("Remote +1 + 4") == []
    assert talanto("CET (+/- 3 hours)") == []
    assert talanto("Anywhere in Latin America") == ["Латинская Америка"]
    assert values({"talanto.meta": "…", "work_format": ["office"], "location": ["Москва"]}) == []


def test_getmatch_only_worldwide() -> None:
    """Criterion 4: a pin in Russia is the vacancy's location, not the remote geography."""

    def getmatch(*location):
        return values(
            {"getmatch.industry": "IT", "work_format": ["remote"], "location": list(location)}
        )

    assert getmatch("Весь мир") == ["Весь мир"]
    assert getmatch("Worldwide") == ["Весь мир"]
    assert getmatch("Россия") == []


def test_hh_and_unknown_platforms_have_nothing() -> None:
    """Criterion 3: hh's country is the vacancy's, so it never becomes the remote geography."""
    hh = {
        "hh.country": "RU",
        "work_format": ["remote"],
        "location": ["Москва"],
        "hh.address": {"city": "Москва"},
    }
    assert values(hh) == []
    assert values({"work_format": ["remote"], "location": ["Москва"]}) == []


def test_canonical_names_and_unknown_values() -> None:
    assert canonical(["РФ", "Russian Federation", "CIS", "Global", "Варшава"], PLACES) == [
        "Россия",
        "СНГ",
        "Весь мир",
        "Польша",
    ]
    assert canonical(["Атлантида", "Атлантида", " США "], PLACES) == ["Атлантида", "США"]
    assert canonical([], PLACES) == []


def test_apply_writes_only_a_non_empty_value() -> None:
    metadata = {"hirehi.country": "Россия", "work_format": ["remote"]}
    origin = dict.fromkeys(metadata, "platform")
    apply_remote_country(metadata, origin, {"props": {"формат": "удалённо по РФ"}}, PLACES)
    assert metadata["remote_country"] == ["Россия"]
    assert origin["remote_country"] == "platform"

    plain = {"hirehi.country": "Россия", "work_format": ["remote"]}
    plain_origin = dict.fromkeys(plain, "platform")
    apply_remote_country(plain, plain_origin, {"props": {"формат": "удалённо"}}, PLACES)
    assert "remote_country" not in plain and "remote_country" not in plain_origin


def test_position_worldwide_covers_the_rest() -> None:
    """Criterion 7: «Весь мир» absorbs other countries of the position."""
    members = [
        Member(1, {"remote_country": ["Весь мир"]}, {}, {"remote_country": "platform"}),
        Member(2, {"remote_country": ["Россия"]}, {}, {"remote_country": "platform"}),
    ]
    merged = merge(members, 1)
    assert merged.metadata["remote_country"] == ["Весь мир"]
    assert merged.fields["remote_country"].status == "union"
