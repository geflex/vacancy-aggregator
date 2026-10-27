"""talanto parsing/mapping on DOM snapshots of the rendered site (no browser, no network)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vacancy_aggregator.connectors.talanto import (
    Card,
    parse_ago,
    parse_cards,
    parse_detail,
    parse_salary,
    search_url,
    to_vacancy,
)
from vacancy_aggregator.domain.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "talanto"
NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def _vacancy(short_id: str):
    path = FIXTURES / f"detail-{short_id}.html"
    detail = parse_detail(path.read_text(encoding="utf-8"), NOW)
    card = Card(external_id=f"{short_id}-uuid", path=f"/jobs/{short_id}-uuid", label="")
    return to_vacancy(card, detail)


def test_cards() -> None:
    cards = parse_cards((FIXTURES / "list.html").read_text(encoding="utf-8"))
    assert len(cards) == 24 and len({c.external_id for c in cards}) == 24
    assert all(len(c.external_id) == 36 and c.path == f"/jobs/{c.external_id}" for c in cards)
    assert parse_cards("<html><body>nothing</body></html>") == []


def test_vacancy_from_the_backlog() -> None:
    """The vacancy the old connector missed (B15)."""
    v = _vacancy("b3e042de")
    assert v.title == "Python-разработчик" and v.published_at == NOW - timedelta(days=7)
    m = v.metadata
    assert m["company"] == "TIQUM" and m["seniority"] == "middle"
    assert m["employment"] == "full" and m["work_format"] == ["remote"]
    assert {"name": "FastAPI"} in m["skills"]
    assert v.description_text and "Python" in v.description_text
    for key, value in m.items():
        validate_value(key, value)


def test_contract_salary_range() -> None:
    m = _vacancy("0030660f").metadata
    assert m["company"] == "RedLab" and m["employment"] == "project"
    assert (m["salary_from"], m["salary_to"], m["salary_currency"]) == (200000, 250000, "RUB")


def test_office_and_city() -> None:
    m = _vacancy("5f3da0a7").metadata
    assert m["company"] == "Сбер" and m["work_format"] == ["office"]
    assert m["location"] == ["г Москва"]


def test_locked_company_is_dropped() -> None:
    assert "company" not in _vacancy("e9a7b7b6").metadata  # "••••••••"


def test_without_company() -> None:
    v = _vacancy("571b3af7")
    assert "company" not in v.metadata and v.metadata["work_format"] == ["remote"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("200 000 – 250 000 ₽", (200000, 250000, "RUB")),
        ("от 2 318$", (2318, None, "USD")),
        ("До 220 000 ₽", (None, 220000, "RUB")),
        ("33 333 – 50 000 INR", (33333, 50000, "INR")),
        ("1 602 €", (1602, None, "EUR")),
    ],
)
def test_parse_salary(text: str, expected) -> None:
    s = parse_salary(text.replace(" ", " "))
    assert (s["salary_from"], s["salary_to"], s["salary_currency"], s["salary_period"]) == (
        *expected,
        "month",
    )


@pytest.mark.parametrize(
    ("text", "delta"),
    [
        ("7 дн. назад", timedelta(days=7)),
        ("3 ч. назад", timedelta(hours=3)),
        ("15 мин. назад", timedelta(minutes=15)),
        ("вчера", timedelta(days=1)),
    ],
)
def test_parse_ago(text: str, delta: timedelta) -> None:
    assert parse_ago(text, NOW) == NOW - delta


def test_search_url() -> None:
    assert search_url({"q": "data engineer", "period": "week"}) == (
        "https://talanto.work/?q=data+engineer&period=week"
    )
    assert search_url({}) == "https://talanto.work/"
