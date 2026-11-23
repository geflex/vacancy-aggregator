"""Habr Career parsing/mapping on page snapshots (spec 012 §3; no browser, no network)."""

from datetime import UTC, datetime
from pathlib import Path

from vacancy_aggregator.connectors.habr import (
    archived_page,
    parse_cards,
    parse_detail,
    search_url,
    to_vacancy,
    vacancy_ref,
)
from vacancy_aggregator.connectors.registry import parse_search_url
from vacancy_aggregator.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "habr"


def _vacancy(vid: str):
    detail = parse_detail((FIXTURES / f"detail-{vid}.html").read_text(encoding="utf-8"))
    assert detail is not None
    return to_vacancy(vid, detail)


def test_cards() -> None:
    cards = parse_cards((FIXTURES / "list.html").read_text(encoding="utf-8"))
    assert len(cards) == 25 and len({c.external_id for c in cards}) == 25
    first = cards[0]
    assert first.external_id == "1000169604" and first.path == "/vacancies/1000169604"
    assert first.published_at == datetime(2026, 10, 30, 21, 27, 24, tzinfo=UTC)
    # Sorted by date: the feed goes back in time.
    dates = [c.published_at for c in cards]
    assert all(dates) and dates == sorted(dates, reverse=True)
    assert parse_cards("<html><body>nothing</body></html>") == []


def test_vacancy_with_salary() -> None:
    v = _vacancy("1000169604")
    assert v.title == "C++ разработчик в offensive security (Windows)Red team"
    assert v.url == "https://career.habr.com/vacancies/1000169604"
    assert v.published_at == datetime(2026, 10, 30, 21, 27, 24, tzinfo=UTC)
    m = v.metadata
    assert m["company"] == "Артис" and m["seniority"] == "senior"
    assert m["location"] == ["Санкт-Петербург"] and "work_format" not in m
    assert (m["salary_from"], m["salary_to"], m["salary_currency"], m["salary_period"]) == (
        200000,
        350000,
        "RUB",
        "month",
    )
    assert m["employment"] == "full" and {"name": "Docker"} in m["skills"]
    assert m["habr.specialization"] == ["Специалист по реверс-инжинирингу"]
    assert v.description_text and "Артис" in v.description_text
    assert "Навыки:" not in v.description_text  # the JSON-LD summary is not the description
    for key, value in m.items():
        validate_value(key, value)


def test_remote_without_salary() -> None:
    m = _vacancy("1000169306").metadata
    assert m["company"] == "2GIS" and m["work_format"] == ["remote"]
    assert "location" not in m and "seniority" not in m
    # "Похожие специалисты получают…" is the site's guess, not the vacancy's salary.
    assert "salary_from" not in m
    assert {"name": "Python"} in m["skills"]


def test_archived_page_is_no_vacancy() -> None:
    for name in ("archived.html", "archived-rendered.html"):
        html = (FIXTURES / name).read_text(encoding="utf-8")
        assert parse_detail(html) is None
        # HTTP 200 with the archive block is a definitive archive, not an uncertain miss.
        assert archived_page(html), name
    alive = (FIXTURES / "detail-1000169604.html").read_text(encoding="utf-8")
    assert not archived_page(alive)


def test_search_url_and_pasted_url() -> None:
    assert search_url({"q": "python", "remote": "true"}) == (
        "https://career.habr.com/vacancies?type=all&q=python&remote=true&sort=date"
    )
    url = (
        "https://career.habr.com/vacancies?page=3&q=python&qid=4&remote=true"
        "&sort=salary_desc&type=all"
    )
    assert parse_search_url("habr", url) == {
        "q": "python",
        "qid": "4",
        "remote": "true",
        "type": "all",
    }


def test_vacancy_ref() -> None:
    url = "https://career.habr.com/vacancies/1000169604"
    assert vacancy_ref(url + "?utm_source=tg") == ("1000169604", url)
    assert vacancy_ref("https://career.habr.com/vacancies?q=python") is None
    assert vacancy_ref("https://habr.com/vacancies/1000169604") is None
