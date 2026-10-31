"""Page data shared by habr, geekjob and getmatch (spec 012 §2): JSON-LD and Russian dates."""

import json
import re
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

MSK = ZoneInfo("Europe/Moscow")
_MONTHS = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6,
    "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12,
}  # fmt: skip
_RU_DATE_RE = re.compile(r"(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?", re.I)
_CURRENCY = {"RUR": "RUB", "RUB": "RUB", "USD": "USD", "EUR": "EUR", "KZT": "KZT", "UAH": "UAH"}
_EMPLOYMENT = {"FULL_TIME": "full", "PART_TIME": "part", "CONTRACTOR": "project",
               "TEMPORARY": "project", "INTERN": "internship"}  # fmt: skip
_PERIOD = {"MONTH": "month", "YEAR": "year", "HOUR": "hour"}


def job_posting(tree: LexborHTMLParser) -> dict[str, Any] | None:
    """The first JSON-LD `JobPosting` of the page (a list or `@graph` may hold it)."""
    for node in tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text())
        except ValueError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return None


def ld_date(value: Any) -> datetime | None:
    """A JSON-LD date or datetime; without a zone it is Moscow time (spec 012 §2)."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=MSK)
    return parsed.astimezone(UTC)


def ru_date(text: str, now: datetime) -> datetime | None:
    """`30 октября`, `29 апреля 2022`, `30 октября 2026 г.` -> Moscow midnight in UTC.

    Without a year: the current one, or the previous if the date would be in the future.
    """
    m = _RU_DATE_RE.search(text)
    if m is None:
        return None
    word = m.group(2).lower()
    month = next((n for stem, n in _MONTHS.items() if word.startswith(stem)), None)
    if month is None:
        return None
    today = now.astimezone(MSK)
    year = int(m.group(3)) if m.group(3) else today.year
    try:
        day = datetime(year, month, int(m.group(1)), tzinfo=MSK)
    except ValueError:
        return None
    if not m.group(3) and day.date() > today.date():
        day = day.replace(year=year - 1)
    return day.astimezone(UTC)


def _number(value: Any) -> float | None:
    if isinstance(value, int | float) and value > 0:
        return value
    if isinstance(value, str):
        try:
            number = float(value.replace(" ", ""))
        except ValueError:
            return None
        return number if number > 0 else None
    return None


def ld_salary(posting: dict[str, Any]) -> dict[str, Any]:
    """`baseSalary` -> salary_from/to/currency/period; nothing without an amount."""
    salary = posting.get("baseSalary")
    if not isinstance(salary, dict):
        return {}
    value = salary.get("value")
    value = value if isinstance(value, dict) else {"value": value}
    low = _number(value.get("minValue")) or _number(value.get("value"))
    high = _number(value.get("maxValue"))
    if low is None and high is None:
        return {}
    out: dict[str, Any] = {"salary_from": low, "salary_to": high}
    currency = str(salary.get("currency") or value.get("currency") or "").upper()
    out["salary_currency"] = _CURRENCY.get(currency, currency or None)
    unit = str(value.get("unitText") or salary.get("unitText") or "").upper()
    out["salary_period"] = _PERIOD.get(unit)
    return {k: (int(v) if isinstance(v, float) else v) for k, v in out.items() if v is not None}


def ld_employment(posting: dict[str, Any]) -> str | None:
    kinds = posting.get("employmentType")
    for kind in kinds if isinstance(kinds, list) else [kinds]:
        if isinstance(kind, str) and kind.upper() in _EMPLOYMENT:
            return _EMPLOYMENT[kind.upper()]
    return None


def ld_remote(posting: dict[str, Any]) -> bool:
    return str(posting.get("jobLocationType") or "").upper() == "TELECOMMUTE"
