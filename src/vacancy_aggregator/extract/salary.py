"""Salary extraction.

Handles «от 3000$», «2-3k USD», «до 250к ₽ net», «$40/час», «ЗП: 200 000 – 250 000».
"""

import re
from typing import Any

_CURRENCIES: list[tuple[str, str]] = [
    # (regex, ISO code); longer alternatives first
    (r"usdt", "USDT"),
    (r"\$|usd|долл(?:ар(?:ов|а)?)?\.?|бакс(?:ов)?", "USD"),
    (r"€|eur|евро", "EUR"),
    (r"£|gbp", "GBP"),
    (r"₽|rub|руб(?:лей|ля|ль)?\.?", "RUB"),
    (r"byn|бел\.?\s?руб(?:лей)?\.?", "BYN"),
    (r"₸|kzt|тенге", "KZT"),  # not "тг": usually means Telegram
    (r"pln|zł|zl|злот(?:ых|ый)", "PLN"),
    (r"₴|uah|грн\.?|гривен", "UAH"),
    (r"₾|gel|лари", "GEL"),
    (r"amd|драм(?:ов)?", "AMD"),
    (r"uzs|сум(?:ов)?", "UZS"),
]
# BYN must be tried before RUB ("бел. руб" contains "руб").
_CURRENCY_ORDER = [
    "USDT",
    "BYN",
    "USD",
    "EUR",
    "GBP",
    "RUB",
    "KZT",
    "PLN",
    "UAH",
    "GEL",
    "AMD",
    "UZS",
]
_BY_CODE = dict((code, rx) for rx, code in _CURRENCIES)
# A currency word must not continue into a longer word ("сум" vs "сумма").
_CUR = "(?:" + "|".join(_BY_CODE[c] for c in _CURRENCY_ORDER) + ")(?![a-zа-яё])"

# Percentages ("100% компенсация больничных") and millions/billions ("raised $781M") are never
# amounts.
_BIG = r"(?:mm?|bn?|млн|млрд|million|billion|миллион\w*|миллиард\w*)(?![a-zа-яё])"
_NUM = (
    r"(?:\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+(?![\d])|\d+(?:[.,]\d+)?)"
    rf"(?!\s?%|\d|\s?{_BIG})"
)
_MULT = r"(?:\s?(?:k|к|тыс\.?|тысяч|thousand)(?![a-zа-яё]))"

_SALARY_RE = re.compile(
    rf"""
    (?P<prefix>\b(?:от|from|до|up\s+to|to)\s*)?
    (?P<cur1>{_CUR})?\s*
    (?P<a>{_NUM})(?P<ma>{_MULT})?
    (?:\s*(?P<sep>-|–|—|до|to)\s*(?P<cur2>{_CUR})?\s*(?P<b>{_NUM})(?P<mb>{_MULT})?)?
    \s*(?P<cur3>{_CUR})?
    """,
    re.IGNORECASE | re.VERBOSE,
)
_KEYWORD_RE = re.compile(
    r"\b(?:з/?п|зарплат\w*|оклад\w*|вилк\w*|доход\w*|компенсац\w*|оплат\w*|salary|compensation|"
    r"pay|rate|ставк\w*|budget|бюджет)\b",
    re.IGNORECASE,
)
_HOUR_RE = re.compile(r"/\s?(?:час|ч|h|hr|hour)\b|в\s+час|per\s+hour|hourly|почасов", re.I)
_UNIT_RE = re.compile(
    r"за\s+(?:1\s+)?(?:задачу|штуку|единицу)|per\s+(?:task|item|unit|piece)", re.I
)
_YEAR_RE = re.compile(r"/\s?(?:год|year|yr)\b|в\s+год|per\s+(?:year|annum)|annual|годов", re.I)
_GROSS_RE = re.compile(r"\bgross\b|до\s+вычета|брутто|гросс", re.I)
_NET_RE = re.compile(r"\bnet\b|на\s+руки|нетто|чистыми", re.I)


def _currency(token: str | None) -> str | None:
    if not token:
        return None
    for code in _CURRENCY_ORDER:
        if re.fullmatch(_BY_CODE[code], token.strip(), re.IGNORECASE):
            return code
    return None


def _number(token: str, mult: str | None) -> float:
    digits = re.sub(r"[   ]", "", token)
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", digits):  # thousands separators
        value = float(re.sub(r"[.,]", "", digits))
    else:
        value = float(digits.replace(",", "."))
    if mult:
        value *= 1000
    return value


def _clean(value: float) -> int | float:
    return int(value) if value == int(value) else round(value, 2)


def extract_salary(text: str) -> dict[str, Any]:
    for line in text.splitlines():
        has_keyword = bool(_KEYWORD_RE.search(line))
        for m in _SALARY_RE.finditer(line):
            currency = _currency(m["cur1"] or m["cur2"] or m["cur3"])
            if currency is None and not has_keyword:
                continue
            a = _number(m["a"], m["ma"])
            b = _number(m["b"], m["mb"]) if m["b"] else None
            # "2-3k": the multiplier written once applies to both ends.
            if b is not None and m["mb"] and not m["ma"] and a < 1000 <= b:
                a *= 1000
            if currency is None and max(a, b or 0) < 1000:
                continue  # "3-5 лет", "2 раза в месяц" next to a keyword
            prefix = (m["prefix"] or "").strip().lower()
            sep = (m["sep"] or "").strip().lower()
            low: float | None
            high: float | None
            if b is not None and sep in {"до", "to"} and prefix in {"от", "from"}:
                low, high = a, b
            elif b is not None:
                low, high = min(a, b), max(a, b)
            elif prefix in {"до", "up to", "to"}:
                low, high = None, a
            else:
                low, high = a, None if prefix in {"от", "from"} else a
            if (high or low or 0) < 10:
                continue
            result: dict[str, Any] = {}
            if low is not None:
                result["salary_from"] = _clean(low)
            if high is not None:
                result["salary_to"] = _clean(high)
            if currency:
                result["salary_currency"] = currency
            tail = line[m.start() :]
            if _UNIT_RE.search(tail):
                result["salary_period"] = "unit"
            elif _HOUR_RE.search(tail):
                result["salary_period"] = "hour"
            elif _YEAR_RE.search(tail):
                result["salary_period"] = "year"
            else:
                result["salary_period"] = "month"
            if _GROSS_RE.search(line):
                result["salary_gross"] = True
            elif _NET_RE.search(line):
                result["salary_gross"] = False
            return result
    return {}
