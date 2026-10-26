"""rvc parsing/mapping on recorded pages (no browser, no network)."""

import json
from pathlib import Path

import pytest

from vacancy_aggregator.connectors.base import ConnectorError
from vacancy_aggregator.connectors.rvc import parse_detail, parse_list, search_url, to_vacancy
from vacancy_aggregator.domain.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "rvc"
LIST_HTML = (FIXTURES / "list.html").read_text(encoding="utf-8")
DETAILS = {
    p.stem.removeprefix("detail-"): parse_detail(p.read_text(encoding="utf-8"))
    for p in FIXTURES.glob("detail-*.html")
}


def _vacancies():
    items, _ = parse_list(LIST_HTML)
    return [to_vacancy(item, DETAILS.get(str(item["id"]))) for item in items]


def test_list_from_flight_data() -> None:
    items, total = parse_list(LIST_HTML)
    assert len(items) == 4 and total > len(items)
    assert all(item["description"] is None for item in items)  # list has no descriptions
    assert parse_list("<html><body>no data</body></html>") is None


def test_board_load_failed_is_an_error() -> None:
    flight = json.dumps('5:{"vacancies":[],"boardLoadFailed":true}')
    html = f"<script>self.__next_f.push([1,{flight}])</script>"
    with pytest.raises(ConnectorError):
        parse_list(html)


def test_vacancies_with_details() -> None:
    vacancies = _vacancies()
    for v in vacancies:
        assert v.url and v.url.startswith("https://app.rvc.global/vacancy/view/")
        assert v.url.endswith(f"-{v.external_id}")
        assert v.published_at is not None and v.published_at.tzinfo is not None
        assert v.metadata["company"] and v.metadata["location"]
        for key, value in v.metadata.items():
            validate_value(key, value)  # normalized fields have valid types/enums
    assert sum(v.description_text is not None for v in vacancies) == len(DETAILS)


def test_detail_gives_description_and_experience() -> None:
    detail = DETAILS["594702"]
    assert detail is not None and not any(
        isinstance(v, str) and v.startswith("$") for v in detail.values()
    )
    v = next(v for v in _vacancies() if v.external_id == "594702")
    assert v.description_html and "<" in v.description_html
    assert v.description_text and "<div" not in v.description_text
    assert v.metadata["work_format"] == ["remote"]
    assert v.metadata["rvc.work_arrangement"] == "REMOTE_IN_COUNTRY"
    assert v.metadata["experience_min"] == 5
    assert v.metadata["salary_period"] == "year"


def test_hourly_salary_and_internship() -> None:
    v = next(v for v in _vacancies() if v.external_id == "594698")
    assert v.metadata["salary_period"] == "hour"
    assert v.metadata["employment"] == "internship"


def test_without_detail_and_salary() -> None:
    v = next(v for v in _vacancies() if v.external_id == "594714")
    assert v.description_text is None and v.raw == {"list": v.raw["list"], "detail": None}
    assert "salary_from" not in v.metadata and "salary_period" not in v.metadata


def test_search_url() -> None:
    params = {"jobFunction": "Back-end Development", "workArrangement": ["FULLY_REMOTE", "HYBRID"],
              "includeWithoutSalary": True}  # fmt: skip
    assert search_url(params, 2) == (
        "https://app.rvc.global/jobs?jobFunction=Back-end+Development"
        "&workArrangement=FULLY_REMOTE%2CHYBRID&includeWithoutSalary=true&page=2"
    )
    assert search_url({}) == "https://app.rvc.global/jobs"
