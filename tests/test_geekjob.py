"""GeekJob parsing/mapping on page snapshots (spec 012 §4; no browser, no network)."""

from datetime import UTC, datetime
from pathlib import Path

from vacancy_aggregator.connectors.geekjob import (
    _seniority,
    parse_cards,
    parse_detail,
    search_url,
    to_vacancy,
    vacancy_ref,
)
from vacancy_aggregator.connectors.registry import parse_search_url
from vacancy_aggregator.domain.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "geekjob"
NOW = datetime(2026, 10, 31, 3, 0, tzinfo=UTC)


def _vacancy(vid: str):
    html = (FIXTURES / f"detail-{vid}.html").read_text(encoding="utf-8")
    detail = parse_detail(html, NOW)
    assert detail is not None
    return to_vacancy(vid, detail)


def test_list_cards() -> None:
    cards = parse_cards((FIXTURES / "list.html").read_text(encoding="utf-8"), NOW)
    assert len(cards) == 20
    assert cards[0].external_id == "6ae4d427e1a859e8ba0e7136"
    assert cards[0].path == "/vacancy/6ae4d427e1a859e8ba0e7136"
    assert cards[0].published_at == datetime(2026, 10, 29, 21, tzinfo=UTC)
    dates = [c.published_at for c in cards]
    assert all(dates) and dates == sorted(dates, reverse=True)


def test_search_cards_repeat_once() -> None:
    """The search repeats cards (60 shown, 49 vacancies) and mixes in old ones."""
    cards = parse_cards((FIXTURES / "search.html").read_text(encoding="utf-8"), NOW)
    assert len(cards) == 49 and len({c.external_id for c in cards}) == 49
    assert min(c.published_at for c in cards if c.published_at).year < 2026


def test_vacancy_with_salary_range() -> None:
    v = _vacancy("6ae4becc6c112782e605c522")
    assert v.title == "Growth Manager (AI-driven)"
    assert v.url == "https://geekjob.ru/vacancy/6ae4becc6c112782e605c522"
    assert v.published_at == datetime(2026, 10, 29, 21, tzinfo=UTC)
    m = v.metadata
    assert m["company"] == "Nexpanse.io" and m["location"] == ["US"]
    assert m["work_format"] == ["remote"] and m["employment"] == "full"
    assert m["experience_min"] == 3 and m["seniority"] == "middle"
    assert m["geekjob.levels"] == "Миддл • Сеньор • Тимлид/Руководитель группы"
    assert (m["salary_from"], m["salary_to"], m["salary_currency"]) == (3500, 6000, "USD")
    assert {"name": "AppsFlyer"} in m["skills"] and m["geekjob.industry"] == ["WEB"]
    # The description, not the block of other vacancies below it.
    assert v.description_text and "Nexpanse" in v.description_text
    for key, value in m.items():
        validate_value(key, value)


def test_single_salary_and_skills() -> None:
    m = _vacancy("6ad0b496115d80a7cd04e2b6").metadata
    assert m["company"] == "Vesper team" and m["seniority"] == "senior"
    assert m["salary_from"] == 300000 and "salary_to" not in m
    assert {"name": "Python"} in m["skills"]


def test_part_time_with_relocation() -> None:
    v = _vacancy("623b065bf2f5ad66cb3f39f5")
    # JSON-LD date; the page text says 20 April for this one.
    assert v.published_at == datetime(2022, 4, 28, 21, tzinfo=UTC)
    m = v.metadata
    assert m["employment"] == "part" and m["geekjob.relocation"] is True


def test_seniority_is_the_lowest_level() -> None:
    assert _seniority(["Сеньор", "Тимлид/Руководитель группы"]) == "senior"
    assert _seniority(["Джуниор", "Миддл"]) == "junior"
    assert _seniority(["Руководитель"]) is None


def test_search_url_and_pasted_url() -> None:
    assert search_url({}) == "https://geekjob.ru/vacancies"
    # Filters work only with the search: without `qs` it is the whole list.
    assert search_url({"rm": "1"}) == "https://geekjob.ru/vacancies"
    assert search_url({"qs": "python", "rm": "1"}) == (
        "https://geekjob.ru/vacancies?qs=python&rm=1&sort=1"
    )
    url = "https://geekjob.ru/vacancies?qs=python&rm=1&sort=0"
    assert parse_search_url("geekjob", url) == {"qs": "python", "rm": "1"}


def test_vacancy_ref() -> None:
    url = "https://geekjob.ru/vacancy/6ae4becc6c112782e605c522"
    assert vacancy_ref(url + "?utm=tg") == ("6ae4becc6c112782e605c522", url)
    assert vacancy_ref("https://geekjob.ru/vacancies/2") is None
    assert vacancy_ref("https://geekjob.ru/hion") is None
