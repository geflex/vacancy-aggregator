"""talanto.work (plan §4.4).

The search page `/?<params>&offset=N` (e.g. `q: python`) loads `/api/jobs/?...` (24 items, newest
first); a vacancy page `/jobs/<uuid>` loads `/api/jobs/<uuid>` with the description. We open the
pages in a browser and read those JSON responses.
"""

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
    JsonCapture,
    Recorder,
    browser_context,
    goto,
    pause,
)
from vacancy_aggregator.connectors.htmltext import html_to_text
from vacancy_aggregator.domain.fields import skill_list

BASE = "https://talanto.work"
PAGE_SIZE = 24
_LIST_RE = re.compile(r"/api/jobs/\?")
_DETAIL_RE = re.compile(r"/api/jobs/[0-9a-f-]{36}$")

_WORK_FORMAT = {"remote": "remote", "office": "office", "hybrid": "hybrid", "onsite": "office"}
_SENIORITY = {"intern": "intern", "junior": "junior", "mid": "middle", "middle": "middle",
              "senior": "senior", "lead": "lead"}  # fmt: skip
_EMPLOYMENT = {"full": "full", "part": "part", "contract": "project", "project": "project",
               "internship": "internship"}  # fmt: skip
_CURRENCY = {"$": "USD", "€": "EUR", "₽": "RUB", "£": "GBP"}


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def to_vacancy(item: dict[str, Any], detail: dict[str, Any] | None) -> NormalizedVacancy:
    """Map list item (+ detail if loaded) to a vacancy."""
    data = {**item, **(detail or {})}
    contacts = data.get("contacts") or {}
    currency = data.get("salary_currency")
    company = data.get("company")
    metadata: dict[str, Any] = {
        # Locked (premium) vacancies come with a masked company: "•••••".
        "company": company if company and company.strip("•· ") else None,
        "location": [data["location"]] if data.get("location") else None,
        "work_format": [_WORK_FORMAT[data["remote_type"]]]
        if data.get("remote_type") in _WORK_FORMAT
        else None,
        "seniority": _SENIORITY.get(data.get("level") or ""),
        "employment": _EMPLOYMENT.get(data.get("employment_type") or ""),
        "salary_from": data.get("salary_min"),
        "salary_to": data.get("salary_max"),
        "salary_currency": _CURRENCY.get(currency, currency) if currency else None,
        "skills": skill_list(data.get("skills")),
        "contacts": [str(v) for v in contacts.values() if v]
        if isinstance(contacts, dict)
        else None,
        "talanto.source": data.get("job_source"),
        "talanto.original_url": data.get("url"),
        "talanto.locked": True if data.get("is_locked") else None,
    }
    if data.get("salary_min") is not None or data.get("salary_max") is not None:
        metadata["salary_period"] = "month"
    html = (detail or {}).get("description")
    return NormalizedVacancy(
        external_id=data["id"],
        title=data.get("title") or "(без заголовка)",
        url=f"{BASE}/jobs/{data['id']}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=_parse_dt(data.get("published_at")),
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"list": item, "detail": detail},
        is_archived=bool((detail or {}).get("closed_at"))
        or (detail or {}).get("is_active") is False,
    )


def search_url(params: dict[str, Any], offset: int = 0) -> str:
    query = {**params, "offset": offset} if offset else params
    return f"{BASE}/?{urlencode(query, doseq=True)}" if query else f"{BASE}/"


class TalantoConnector(Connector):
    platform: ClassVar[str] = "talanto"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        async with browser_context(ctx) as context:
            page = await context.new_page()
            capture = JsonCapture(_LIST_RE).attach(page)
            detail_capture = JsonCapture(_DETAIL_RE).attach(page)

            # 1. Collect new list items for every preset (newest first, stop at known/old).
            new_items: dict[str, dict[str, Any]] = {}
            for preset_no, params in enumerate(ctx.source.search_params()):
                offset = 0
                while len(new_items) < ctx.max_items:
                    await goto(page, search_url(params, offset), site="talanto")
                    await page.wait_for_load_state("networkidle")
                    await capture.settle()
                    pages = [d for _, d in capture.take() if isinstance(d, dict) and "items" in d]
                    if not pages:
                        if offset == 0:
                            raise ConnectorError(
                                "talanto: страница поиска не загрузила список вакансий — "
                                "возможно, изменился сайт"
                            )
                        break
                    data = pages[-1]
                    recorder.save(f"list-p{preset_no}-{offset}", data)
                    items = data.get("items") or []
                    fresh = 0
                    too_old = False
                    for item in items:
                        published = _parse_dt(item.get("published_at"))
                        if published and published < ctx.since:
                            too_old = True
                            break
                        if item["id"] in new_items or await ctx.known(item["id"]):
                            continue
                        new_items[item["id"]] = item
                        fresh += 1
                        if len(new_items) >= ctx.max_items:
                            break
                    offset += PAGE_SIZE
                    # Sorted newest first: a page without new items means we caught up.
                    if too_old or fresh == 0 or offset >= int(data.get("total") or 0):
                        break
                    await pause()
            ctx.log.info("talanto: %d new vacancies to open", len(new_items))

            # 2. Open each new vacancy for the description (locked ones have none).
            for job_id, item in new_items.items():
                detail = None
                if not item.get("is_locked"):
                    await pause()
                    await goto(page, f"{BASE}/jobs/{job_id}", site="talanto")
                    await page.wait_for_load_state("networkidle")
                    await detail_capture.settle()
                    details = [d for u, d in detail_capture.take() if u.endswith(job_id)]
                    detail = details[-1] if details else None
                    if detail is not None:
                        recorder.save(f"detail-{job_id}", detail)
                yield to_vacancy(item, detail)
