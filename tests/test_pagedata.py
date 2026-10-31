"""Shared page data of habr, geekjob, getmatch: Russian dates and JSON-LD (spec 012 §2)."""

from datetime import UTC, datetime

import pytest
from selectolax.lexbor import LexborHTMLParser

from vacancy_aggregator.connectors.pagedata import (
    job_posting,
    ld_date,
    ld_employment,
    ld_salary,
    ru_date,
)

NOW = datetime(2026, 10, 31, 3, 0, tzinfo=UTC)  # 06:00 in Moscow


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("30 октября", datetime(2026, 10, 29, 21, tzinfo=UTC)),
        ("1 мая", datetime(2026, 4, 30, 21, tzinfo=UTC)),
        ("3 марта", datetime(2026, 3, 2, 21, tzinfo=UTC)),
        ("29 апреля 2022", datetime(2022, 4, 28, 21, tzinfo=UTC)),
        ("30 октября 2026 г.", datetime(2026, 10, 29, 21, tzinfo=UTC)),
        # A day of the year still ahead is last year's.
        ("5 декабря", datetime(2025, 12, 4, 21, tzinfo=UTC)),
        ("вчера", None),
        ("31 февраля", None),
    ],
)
def test_ru_date(text: str, expected: datetime | None) -> None:
    assert ru_date(text, NOW) == expected


def test_ld_date() -> None:
    assert ld_date("2026-10-30") == datetime(2026, 10, 29, 21, tzinfo=UTC)
    assert ld_date("2026-10-30T15:27:27.5") == datetime(2026, 10, 30, 12, 27, 27, 500000, UTC)
    assert ld_date("2026-10-31T00:27:24+03:00") == datetime(2026, 10, 30, 21, 27, 24, tzinfo=UTC)
    assert ld_date("") is None and ld_date(None) is None and ld_date("soon") is None


def test_job_posting_salary_and_employment() -> None:
    html = """<script type="application/ld+json">{"@type": "BreadcrumbList"}</script>
    <script type="application/ld+json">{"@type": "JobPosting", "employmentType": "PART_TIME",
     "baseSalary": {"currency": "RUR", "value": {"minValue": 200000.0, "maxValue": 350000.0,
     "unitText": "MONTH"}}}</script>"""
    posting = job_posting(LexborHTMLParser(html))
    assert posting is not None and ld_employment(posting) == "part"
    assert ld_salary(posting) == {
        "salary_from": 200000,
        "salary_to": 350000,
        "salary_currency": "RUB",
        "salary_period": "month",
    }
    # A currency without an amount (getmatch) is no salary.
    assert ld_salary({"baseSalary": {"currency": "RUB", "value": {"unitText": "MONTH"}}}) == {}
    assert job_posting(LexborHTMLParser("<p>no data</p>")) is None
