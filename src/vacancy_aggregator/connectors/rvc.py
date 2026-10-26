"""rvc.global (plan §4.4).

The public catalog `app.rvc.global/jobs?<params>&page=N` (N is 0-based, 15 items, newest first by
`createdAt`) is Next.js SSR: the list props `{vacancies, total}` are embedded in the RSC flight data
(`self.__next_f.push`). Search params of a preset go to that URL as is (lists joined with commas,
bools as `true`/`false`), e.g. `jobFunction: Back-end Development`, `workArrangement: [HYBRID]`.
The site's own "Load more" calls `/api/vacancies/browse`, which `robots.txt` disallows, so we only
read the server-rendered pages. List items have every field except the description; a vacancy page
`/vacancy/view/<maskedId>` adds it (JSON-LD `JobPosting`) plus a few fields from its flight data.
"""

import json
import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urlencode

from selectolax.lexbor import LexborHTMLParser

from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
)
from vacancy_aggregator.connectors.browser import Recorder, browser_context, goto, pause
from vacancy_aggregator.connectors.htmltext import html_to_text
from vacancy_aggregator.domain.fields import skill_list

BASE = "https://app.rvc.global"
PAGE_SIZE = 15
_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')

_WORK_FORMAT = {"ON_SITE": "office", "HYBRID": "hybrid", "FULLY_REMOTE": "remote",
                "REMOTE_IN_COUNTRY": "remote"}  # fmt: skip
_SENIORITY = {"INTERN": "intern", "JUNIOR": "junior", "MIDDLE": "middle", "SENIOR": "senior",
              "LEAD": "lead", "HEAD": "lead"}  # fmt: skip
_EMPLOYMENT = {"FULL_TIME": "full", "PART_TIME": "part", "CONTRACT": "project",
               "FREELANCE": "project", "INTERNSHIP": "internship"}  # fmt: skip
_PERIOD = {"annual": "year", "yearly": "year", "monthly": "month", "hourly": "hour"}


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _flight(html: str) -> str:
    """Concatenated RSC flight data of a Next.js page."""
    return "".join(json.loads(m.group(1)) for m in _PUSH_RE.finditer(html))


def _find_object(flight: str, key: str) -> dict[str, Any] | None:
    """First JSON object in the flight data that starts with `key`."""
    start = flight.find(f'{{"{key}":')
    if start < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(flight, start)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def parse_list(html: str) -> tuple[list[dict[str, Any]], int] | None:
    """List page -> (items, total); None if the page has no list props (layout changed)."""
    props = _find_object(_flight(html), "vacancies")
    if props is None or not isinstance(props.get("vacancies"), list):
        return None
    if props.get("boardLoadFailed") and not props["vacancies"]:
        raise ConnectorError("rvc: сайт не смог загрузить выдачу (boardLoadFailed)")
    return props["vacancies"], int(props.get("total") or 0)


def _job_posting(html: str) -> dict[str, Any] | None:
    for node in LexborHTMLParser(html).css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text())
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return None


def parse_detail(html: str) -> dict[str, Any] | None:
    """Vacancy page -> flight `vacancy` object + JSON-LD description; None if neither found."""
    found = _find_object(_flight(html), "vacancy")
    vacancy = found.get("vacancy") if found else None
    # Long texts are references to other flight rows ("$66"); the description comes from JSON-LD.
    detail = {
        k: v
        for k, v in (vacancy if isinstance(vacancy, dict) else {}).items()
        if not (isinstance(v, str) and v.startswith("$"))
    }
    posting = _job_posting(html)
    if posting:
        detail["description"] = posting.get("description")
        for key in ("datePosted", "validThrough"):
            if posting.get(key):
                detail.setdefault(key, posting[key])
    return detail or None


def to_vacancy(item: dict[str, Any], detail: dict[str, Any] | None) -> NormalizedVacancy:
    """Map list item (+ detail if loaded) to a vacancy."""
    data = {**item, **(detail or {})}
    salary = data.get("salary") or {}
    countries = data.get("eligibleCountries") or []
    location = list(data.get("locations") or [])
    if data.get("countryName") and data["countryName"] not in location:
        location.append(data["countryName"])
    experience = data.get("experienceInYears")
    if not isinstance(experience, (int, float)) or isinstance(experience, bool):
        experience = None
    metadata: dict[str, Any] = {
        "company": data.get("companyName") or None,
        "location": location or None,
        "work_format": [_WORK_FORMAT[data["workArrangement"]]]
        if data.get("workArrangement") in _WORK_FORMAT
        else None,
        "seniority": _SENIORITY.get(data.get("seniorityLevel") or ""),
        "employment": _EMPLOYMENT.get(data.get("employmentType") or ""),
        "experience_min": experience,
        "salary_from": salary.get("min"),
        "salary_to": salary.get("max"),
        "salary_currency": salary.get("currencyCode"),
        "salary_period": _PERIOD.get(salary.get("frequency") or "")
        if salary.get("min") is not None or salary.get("max") is not None
        else None,
        "skills": skill_list(data.get("skills")),
        "rvc.work_arrangement": data.get("workArrangement"),
        "rvc.industry": data.get("industry"),
        "rvc.job_function": data.get("jobFunction"),
        "rvc.key_competency": data.get("keyCompetency"),
        "rvc.track": data.get("contributionTrack"),
        "rvc.languages": data.get("requiredLanguageCodes") or None,
        "rvc.eligible_countries": [c["code"] for c in countries if c.get("code")] or None,
        "rvc.relocation": True if data.get("relocationSupported") else None,
        "rvc.date_posted": (data.get("datePosted") or "")[:10] or None,
        "rvc.valid_through": (data.get("validThrough") or "")[:10] or None,
    }
    html = (detail or {}).get("description")
    return NormalizedVacancy(
        external_id=str(item["id"]),
        title=data.get("position") or data.get("title") or "(без заголовка)",
        url=f"{BASE}/vacancy/view/{item['maskedId']}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=_parse_dt(item.get("createdAt")),
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"list": item, "detail": detail},
    )


def _query_value(value: Any) -> str:
    if isinstance(value, list):
        return ",".join(map(str, value))
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def search_url(params: dict[str, Any], page: int = 0) -> str:
    query = {k: _query_value(v) for k, v in params.items()}
    if page:
        query["page"] = str(page)
    return f"{BASE}/jobs?{urlencode(query)}" if query else f"{BASE}/jobs"


class RvcConnector(Connector):
    platform: ClassVar[str] = "rvc"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        async with browser_context(ctx) as context:
            page = await context.new_page()

            # 1. Collect new list items for every preset (newest first, stop at known/old).
            new_items: dict[str, dict[str, Any]] = {}
            first = True
            for preset_no, params in enumerate(ctx.source.search_params()):
                page_no = 0
                while len(new_items) < ctx.max_items:
                    if not first:
                        await pause()
                    first = False
                    response = await goto(page, search_url(params, page_no), site="rvc")
                    html = await response.text() if response else await page.content()
                    parsed = parse_list(html)
                    if parsed is None:
                        raise ConnectorError(
                            "rvc: страница поиска не содержит списка вакансий — "
                            "возможно, изменился сайт"
                        )
                    items, total = parsed
                    recorder.save(f"list-p{preset_no}-{page_no}.html", html)
                    fresh = 0
                    too_old = False
                    for item in items:
                        published = _parse_dt(item.get("createdAt"))
                        if published and published < ctx.since:
                            too_old = True
                            break
                        job_id = str(item["id"])
                        if job_id in new_items or await ctx.known(job_id):
                            continue
                        new_items[job_id] = item
                        fresh += 1
                        if len(new_items) >= ctx.max_items:
                            break
                    page_no += 1
                    # Sorted newest first: a page without new items means we caught up.
                    if too_old or fresh == 0 or page_no * PAGE_SIZE >= total:
                        break
            ctx.log.info("rvc: %d new vacancies to open", len(new_items))

            # 2. Open each new vacancy page for the description.
            for job_id, item in new_items.items():
                await pause()
                url = f"{BASE}/vacancy/view/{item['maskedId']}"
                response = await goto(page, url, site="rvc")
                detail = None
                if response is not None and response.ok:
                    html = await response.text()
                    detail = parse_detail(html)
                    recorder.save(f"detail-{job_id}.html", html)
                if detail is None:
                    ctx.log.warning("rvc: no details on %s", url)
                yield to_vacancy(item, detail)
