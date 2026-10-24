"""hh.ru via the website (plan §4.4, spec §3.1).

The API's vacancy search needs an application token, so we open the site in a browser. Both the
search page `/search/vacancy?text=<kw>&order_by=publication_time&page=N` (50 items, newest first)
and the vacancy page `/vacancy/<id>` embed their state as JSON in
`<template id="HH-Lux-InitialState">`: `vacancySearchResult.vacancies` and
`vacancyView.vacancyFull.vacancy` (with the description HTML). We read that instead of the DOM.
"""

import json
import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urlencode

from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
)
from vacancy_aggregator.connectors.browser import (
    Recorder,
    browser_context,
    goto,
    pause,
)
from vacancy_aggregator.connectors.htmltext import html_to_text

BASE = "https://hh.ru"
# Template content is parsed as text, so `textContent` gives the JSON with entities decoded.
_STATE_JS = """() => {
  const t = document.getElementById('HH-Lux-InitialState');
  return t ? (t.content ? t.content.textContent : t.textContent) : null;
}"""
# The API calls it `period`, the site `search_period`; config uses the API name.
_PARAM_ALIASES = {"period": "search_period"}

_WORK_FORMAT = {"REMOTE": "remote", "ON_SITE": "office", "HYBRID": "hybrid"}
_EMPLOYMENT = {"FULL": "full", "PART": "part", "SIDE_JOB": "part", "PROJECT": "project",
               "PROBATION": "internship"}  # fmt: skip
_EXPERIENCE = {"noExperience": "0", "between1And3": "1-3", "between3And6": "3-6",
               "moreThan6": "6+"}  # fmt: skip
_SALARY_PERIOD = {"MONTH": "month", "YEAR": "year", "HOUR": "hour"}
_CURRENCY = {"RUR": "RUB"}
# Checked in order: "Senior Team Lead" is a lead.
_SENIORITY = [
    ("lead", re.compile(r"\b(team\s*lead|tech\s*lead|lead|тимлид|техлид|лид)\b", re.I)),
    ("intern", re.compile(r"\b(intern|стаж[её]р\w*)\b", re.I)),
    ("junior", re.compile(r"\b(junior|младш\w+)\b", re.I)),
    ("senior", re.compile(r"\b(senior|старш\w+)\b", re.I)),
    ("middle", re.compile(r"\bmiddle\b", re.I)),
]


def search_query(keyword: str, params: dict[str, Any], page: int = 0) -> str:
    """Query string of the search page: every source param except `mode`, lists repeated."""
    query: dict[str, Any] = {"text": keyword, "order_by": "publication_time"}
    for key, value in params.items():
        if key == "mode" or value is None:
            continue
        if isinstance(value, bool):
            value = str(value).lower()
        query[_PARAM_ALIASES.get(key, key)] = value
    if page:
        query["page"] = page
    return urlencode(query, doseq=True)


def parse_state(text: str | None) -> dict[str, Any]:
    if not text:
        raise ConnectorError(
            "hh: на странице нет встроенного состояния (HH-Lux-InitialState) — "
            "возможно, изменился сайт"
        )
    return json.loads(text)


def search_page(state: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    """List items of a search page and whether there is a next page."""
    result = state.get("vacancySearchResult")
    if not isinstance(result, dict):
        raise ConnectorError(
            "hh: страница поиска без vacancySearchResult — возможно, изменился сайт"
        )
    next_page = (result.get("paging") or {}).get("next") or {}
    return result.get("vacancies") or [], bool(next_page) and not next_page.get("disabled")


def vacancy_detail(state: dict[str, Any]) -> dict[str, Any] | None:
    return ((state.get("vacancyView") or {}).get("vacancyFull") or {}).get("vacancy")


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _published(data: dict[str, Any]) -> datetime | None:
    # Vacancy page: `publicationTimeIso`; search item: `publicationTime.$`.
    value = data.get("publicationTimeIso") or (data.get("publicationTime") or {}).get("$")
    return _parse_dt(value)


def _codes(data: dict[str, Any], key: str) -> list[str]:
    """Enum list: flat on the vacancy page, wrapped in search items: [{"<key>Element": [...]}]."""
    return [
        str(c)
        for r in data.get(key) or []
        for c in (r.get(f"{key}Element", []) if isinstance(r, dict) else [r])
    ]


def _work_formats(data: dict[str, Any]) -> list[str] | None:
    codes = _codes(data, "workFormats")
    if not codes and data.get("@workSchedule") == "remote":
        codes = ["REMOTE"]
    formats = list(dict.fromkeys(_WORK_FORMAT[c] for c in codes if c in _WORK_FORMAT))
    return formats or None


def _employment(data: dict[str, Any]) -> str | None:
    if data.get("internship"):
        return "internship"
    code = data.get("employmentForm") or (data.get("employment") or {}).get("@type")
    return _EMPLOYMENT.get(code or "")


def _seniority(title: str) -> str | None:
    for level, pattern in _SENIORITY:
        if pattern.search(title):
            return level
    return None


def _contacts(info: Any) -> list[str] | None:
    """Public contacts (rarely shown to anonymous users)."""
    if not isinstance(info, dict):
        return None
    contacts = [info["email"]] if info.get("email") else []
    for phone in info.get("phones") or []:
        if isinstance(phone, dict):
            number = phone.get("formatted") or "".join(
                str(phone.get(k) or "") for k in ("country", "city", "number")
            )
            if number:
                contacts.append(number if number.startswith("+") else f"+{number}")
    return contacts or None


def to_vacancy(item: dict[str, Any], detail: dict[str, Any] | None) -> NormalizedVacancy:
    """Map search item (+ vacancy page state if loaded) to a vacancy."""
    data = {**item, **(detail or {})}
    vacancy_id = str(data["vacancyId"])
    title = data.get("name") or "(без заголовка)"
    company = data.get("company") or {}
    salary = data.get("compensation") or {}
    has_salary = salary.get("from") is not None or salary.get("to") is not None
    currency = salary.get("currencyCode") if has_salary else None
    address = data.get("address") or {}
    area = data.get("area") or {}
    metadata: dict[str, Any] = {
        "company": company.get("visibleName") or company.get("name"),
        "salary_from": salary.get("from"),
        "salary_to": salary.get("to"),
        "salary_currency": _CURRENCY.get(currency, currency) if currency else None,
        "salary_gross": salary.get("gross") if has_salary else None,
        "salary_period": _SALARY_PERIOD.get(salary.get("mode") or "") if has_salary else None,
        "location": [area["name"]] if area.get("name") else None,
        "work_format": _work_formats(data),
        "employment": _employment(data),
        "experience": _EXPERIENCE.get(data.get("workExperience") or ""),
        "seniority": _seniority(title),
        "skills": [str(s) for s in data.get("keySkills") or []] or None,
        "contacts": _contacts(data.get("contactInfo")),
        "hh.experience": data.get("workExperience"),
        "hh.schedule": _codes(data, "workScheduleByDays") or data.get("@workSchedule"),
        "hh.working_hours": _codes(data, "workingHours") or None,
        "hh.employment_form": data.get("employmentForm"),
        "hh.address": address.get("displayName"),
        "hh.employer_id": str(company["id"]) if company.get("id") else None,
        "hh.it_accredited": True if company.get("accreditedITEmployer") else None,
    }
    status = (detail or {}).get("status") or {}
    html = (detail or {}).get("description")
    return NormalizedVacancy(
        external_id=vacancy_id,
        title=title,
        url=f"{BASE}/vacancy/{vacancy_id}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=_published(data),
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"list": item, "detail": detail},
        is_archived=bool(status.get("archived")),
    )


class HhConnector(Connector):
    platform: ClassVar[str] = "hh"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        params = ctx.source.params.model_dump()
        if params.get("mode") == "api":
            raise ConnectorError(
                "hh: режим api требует токена приложения hh и не реализован — используйте "
                "mode: scrape"
            )
        recorder = Recorder(ctx)
        async with browser_context(ctx, proxy=ctx.env.hh_proxy_url) as context:
            page = await context.new_page()

            # 1. Collect new list items for every keyword (newest first, stop at known/old).
            new_items: dict[str, dict[str, Any]] = {}
            for keyword in ctx.keywords:
                page_no = 0
                while len(new_items) < ctx.max_items:
                    url = f"{BASE}/search/vacancy?{search_query(keyword, params, page_no)}"
                    await goto(page, url, site="hh")
                    state = parse_state(await page.evaluate(_STATE_JS))
                    items, has_next = search_page(state)
                    recorder.save(f"search-{keyword}-{page_no}", state["vacancySearchResult"])
                    fresh = 0
                    too_old = False
                    for item in items:
                        published = _published(item)
                        if published and published < ctx.since:
                            too_old = True
                            break
                        vacancy_id = str(item["vacancyId"])
                        if vacancy_id in new_items or await ctx.known(vacancy_id):
                            continue
                        new_items[vacancy_id] = item
                        fresh += 1
                        if len(new_items) >= ctx.max_items:
                            break
                    page_no += 1
                    # Sorted newest first: a page without new items means we caught up.
                    if too_old or fresh == 0 or not has_next:
                        break
                    await pause()
            ctx.log.info("hh: %d new vacancies to open", len(new_items))

            # 2. Open each new vacancy for the description. Without it we skip the item: it stays
            # unknown and is retried next run.
            for vacancy_id, item in new_items.items():
                await pause()
                await goto(page, f"{BASE}/vacancy/{vacancy_id}", site="hh")
                text = await page.evaluate(_STATE_JS)
                detail = vacancy_detail(parse_state(text)) if text else None
                if detail is None or str(detail.get("vacancyId")) != vacancy_id:
                    ctx.log.warning("hh: vacancy %s page has no vacancy data, skipped", vacancy_id)
                    continue
                recorder.save(f"vacancy-{vacancy_id}", detail)
                yield to_vacancy(item, detail)
