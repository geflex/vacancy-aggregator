"""Experience in months and years, month formatting, the resume's file name."""

import re
from collections.abc import Iterable
from datetime import date

from vacancy_aggregator.cv.model import (
    Company,
    Lang,
)

_MONTHS = {
    "ru": "январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь",
    "en": "January February March April May June July August September October November December",
}


def _month_index(value: str) -> int:
    year, month = value.split("-")
    return int(year) * 12 + int(month) - 1


def _interval(company: Company, today: date) -> tuple[int, int]:
    """Months `[start, end)`; the end month counts: 2025-07..2026-07 is 13 months."""
    end = _month_index(company.end) if company.end else today.year * 12 + today.month - 1
    return _month_index(company.start), end + 1


def union_months(intervals: Iterable[tuple[int, int]]) -> int:
    """Months covered by the intervals; overlaps are counted once."""
    total, current = 0, None
    for start, end in sorted(intervals):
        if current is None or start > current[1]:
            if current is not None:
                total += current[1] - current[0]
            current = [start, end]
        else:
            current[1] = max(current[1], end)
    if current is not None:
        total += current[1] - current[0]
    return total


def experience_months(companies: Iterable[Company], today: date) -> int:
    return union_months(_interval(c, today) for c in companies)


def years_of_experience(companies: Iterable[Company], today: date) -> int:
    """`{years}`: the experience at the resume's companies in full years (spec 009 §3.1)."""
    return experience_months(companies, today) // 12


def _format_month(value: str, fmt: str, lang: Lang) -> str:
    year, month = value.split("-")
    if fmt == "MM.YYYY":
        return f"{month}.{year}"
    if fmt == "month":
        return f"{_MONTHS[lang].split()[int(month) - 1]} {year}"
    return f"{year}.{month}"


_LATIN = "a b v g d e e zh z i y k l m n o p r s t u f kh ts ch sh shch - y - e yu ya"


_TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя", _LATIN.split(" "), strict=True))


def _translit(text: str) -> str:
    out = []
    for ch in text:
        low = ch.lower()
        if low in _TRANSLIT:
            t = _TRANSLIT[low].replace("-", "")
            out.append(t.capitalize() if ch != low else t)
        else:
            out.append(ch)
    return "".join(out)


def filename(
    template: str, *, name: str, title: str, grade: str, lang: Lang, direction: str = ""
) -> str:
    """`{name}_{grade}_Python` → `Dmitry_Geflikh_Senior_Python.pdf` (spec 010 §7.1);
    `{direction}` — the direction's spelling (spec 031 §3.5)."""
    values = {
        "{name}": name,
        "{title}": title,
        "{grade}": grade,
        "{lang}": lang,
        "{direction}": direction,
    }
    text = re.sub(r"\{(name|title|grade|lang|direction)\}", lambda m: values[m.group()], template)
    text = _translit(text)
    text = re.sub(r"[^\w.-]+", "_", text, flags=re.ASCII).strip("_.")
    return f"{text or 'cv'}.pdf"
