"""getmatch parsing/mapping on page snapshots (spec 012 §5; no browser, no network)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from vacancy_aggregator.connectors.getmatch import (
    parse_cards,
    parse_detail,
    parse_salary,
    search_url,
    to_vacancy,
    vacancy_ref,
)
from vacancy_aggregator.connectors.registry import parse_search_url
from vacancy_aggregator.domain.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "getmatch"


def _vacancy(name: str):
    detail = parse_detail((FIXTURES / f"{name}.html").read_text(encoding="utf-8"))
    assert detail is not None
    return to_vacancy(name.removeprefix("detail-"), detail)


def test_cards_with_promoted_ones() -> None:
    """Page 1: 22 cards, promoted ones on top repeat a feed vacancy."""
    cards = parse_cards((FIXTURES / "list.html").read_text(encoding="utf-8"))
    assert len(cards) == 21 and len({c.external_id for c in cards}) == 21
    assert cards[0].external_id == "36738"
    assert cards[0].href == "/vacancies/36738-data-scientist-fast-track?s=offers"
    assert len(parse_cards((FIXTURES / "list-p2.html").read_text(encoding="utf-8"))) == 20


def test_vacancy_with_approximate_net_salary() -> None:
    v = _vacancy("detail-34287")
    assert v.title == "Senior .NET C#" and v.url == "https://getmatch.ru/vacancies/34287"
    assert v.published_at == datetime(2026, 10, 30, 12, 27, 27, 568310, UTC)
    assert not v.is_archived
    m = v.metadata
    assert m["company"] == "getmatch agency" and m["seniority"] == "senior"
    assert m["english_level"] == "B1" and m["experience_min"] == 5
    assert m["work_format"] == ["hybrid", "remote"] and m["location"] == ["Москва", "Россия"]
    assert (m["salary_from"], m["salary_currency"], m["salary_period"]) == (350000, "RUB", "month")
    assert m["salary_gross"] is False and m["getmatch.salary_approx"] is True
    assert m["employment"] == "full" and {"name": "C#"} in m["skills"]
    for key, value in m.items():
        validate_value(key, value)


def test_vacancy_without_salary() -> None:
    m = _vacancy("detail-35378").metadata
    assert m["company"] == "Сбер" and m["work_format"] == ["office"]
    assert "salary_from" not in m and "english_level" not in m
    assert m["getmatch.specialization"] == [
        "Python",
        "Data Scientist & Machine Learning",
        "Data Engineering",
    ]
    assert m["getmatch.industry"] == "Банки / Финтех"


def test_archived_vacancy() -> None:
    v = _vacancy("archived")
    assert v.is_archived and v.published_at is None  # no JobPosting on an archived page
    assert (v.metadata["salary_from"], v.metadata["salary_to"]) == (250000, 300000)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("от 350 000 ₽/‍мес на руки",
         {"salary_from": 350000, "salary_currency": "RUB", "salary_period": "month",
          "salary_gross": False}),
        ("250 000 —‍ 300 000 ₽/‍мес до налогов",
         {"salary_from": 250000, "salary_to": 300000, "salary_currency": "RUB",
          "salary_period": "month", "salary_gross": True}),
        ("до 5 000 $/мес на руки",
         {"salary_to": 5000, "salary_currency": "USD", "salary_period": "month",
          "salary_gross": False}),
        ("", {}),
    ],
)  # fmt: skip
def test_parse_salary(text: str, expected: dict) -> None:
    assert parse_salary(text) == expected


def test_search_url_and_pasted_url() -> None:
    assert search_url({"sp": ["python", "golang"], "pa": "7d"}) == (
        "https://getmatch.ru/vacancies?sp=python&sp=golang&pa=7d"
    )
    url = (
        "https://getmatch.ru/vacancies?p=2&sa=200000&pa=7d&l=remote"
        "&s=landing_ca_vacancies&sp=python"
    )
    assert parse_search_url("getmatch", url) == {
        "sa": "200000",
        "pa": "7d",
        "l": "remote",
        "sp": "python",
    }


def test_vacancy_ref() -> None:
    url = "https://getmatch.ru/vacancies/34287"
    assert vacancy_ref("https://getmatch.ru/vacancies/34287-senior-net-c?s=offers") == (
        "34287",
        url,
    )
    assert vacancy_ref(url) == ("34287", url)
    assert vacancy_ref("https://getmatch.ru/vacancies?sp=python") is None
    assert vacancy_ref("https://getmatch.ru/vacancies/remote/middle") is None
