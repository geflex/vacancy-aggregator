"""hirify.me (plan §4.4).

Nuxt SSR: the search page `/?<params>&page=N` (e.g. `search: python`; 15 items) and a vacancy
page `/jobs/<id>-<slug>` embed the API response in `<script id="__NUXT_DATA__">`
(devalue-serialized). We open the pages in a browser and read that payload instead of the DOM;
the site loads no list/detail XHR by itself.

The feed is sorted by `updated_at` desc ("newest"), and the site bumps `updated_at` of old
vacancies every few hours, so a page of known items does not mean we caught up. The cursor keeps
per preset the newest `updated_at` seen; paging stops below it.
"""

import json
import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urlencode

from vacancy_aggregator.config.models import preset_key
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
from vacancy_aggregator.domain.fields import skill_list

BASE = "https://hirify.me"
LIST_KEY = "feed-fetch-service"
# Safety cap per preset when there is no cursor to stop at (15 items per page).
MAX_PAGES = 20
_NUXT_JS = "() => document.getElementById('__NUXT_DATA__')?.textContent ?? null"
# Premium vacancies hide the recruiter behind a placeholder: "%hirify_global% is recruiting…".
_PLACEHOLDER_RE = re.compile(r"%hirify_\w+%")

_WORK_FORMAT = {"remote": "remote", "onsite": "office", "hybrid": "hybrid"}
_SENIORITY = {"intern": "intern", "junior": "junior", "middle": "middle", "senior": "senior",
              "lead": "lead", "head": "lead"}  # fmt: skip
_EMPLOYMENT = {"fulltime": "full", "parttime": "part", "project": "project",
               "internship": "internship"}  # fmt: skip
_ENGLISH = {"a1": "A1", "a2": "A2", "b1": "B1", "b2": "B2", "c1": "C1", "c2": "C2",
            "native": "native"}  # fmt: skip
_PERIODS = ("month", "year", "hour")
# devalue wrappers Nuxt uses for refs/reactive state: ["Reactive", idx].
_WRAPPERS = {"Reactive", "ShallowReactive", "Ref", "ShallowRef", "EmptyRef", "EmptyShallowRef"}


def parse_nuxt_data(text: str) -> dict[str, Any]:
    """Decode a Nuxt 3 `__NUXT_DATA__` payload (devalue flat array of index refs)."""
    values = json.loads(text)
    cache: dict[int, Any] = {}

    def hydrate(i: int) -> Any:
        if i < 0:  # undefined, hole, NaN, ±Infinity, -0
            return None
        if i in cache:
            return cache[i]
        value = values[i]
        if isinstance(value, list):
            if value and isinstance(value[0], str):  # typed: ["Date", iso], ["Set", ...], ...
                kind, args = value[0], value[1:]
                if kind in _WRAPPERS:
                    result: Any = hydrate(args[0]) if args else None
                elif kind == "Date":
                    result = args[0]
                elif kind == "Set":
                    result = [hydrate(x) for x in args]
                elif kind == "Map":
                    result = {
                        str(hydrate(args[k])): hydrate(args[k + 1]) for k in range(0, len(args), 2)
                    }
                else:  # null-prototype object, RegExp, BigInt…: not used by the payloads we read
                    result = None
                cache[i] = result
                return result
            items: list[Any] = []
            cache[i] = items
            items.extend(hydrate(x) for x in value)
            return items
        if isinstance(value, dict):
            obj: dict[str, Any] = {}
            cache[i] = obj
            for key, ref in value.items():
                obj[key] = hydrate(ref)
            return obj
        return value

    root = hydrate(0)
    return root if isinstance(root, dict) else {}


def list_page(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Laravel paginator from a search page: {current_page, last_page, total, data: [...]}."""
    page = (payload.get("data") or {}).get(LIST_KEY)
    return page if isinstance(page, dict) and isinstance(page.get("data"), list) else None


def detail_of(payload: dict[str, Any], vacancy_id: int | str) -> dict[str, Any] | None:
    """Vacancy from its page payload (key `vacancy-<id>-<slug>`)."""
    for key, value in (payload.get("data") or {}).items():
        is_vacancy = key.startswith("vacancy-") and isinstance(value, dict)
        if is_vacancy and str(value.get("id")) == str(vacancy_id):
            return value
    return None


def search_url(params: dict[str, Any], page: int = 1) -> str:
    # Multi-valued filters go comma-joined: `work_format=remote,hybrid`.
    query = {k: ",".join(map(str, v)) if isinstance(v, list) else v for k, v in params.items()}
    if page > 1:
        query["page"] = page
    return f"{BASE}/?{urlencode(query)}" if query else f"{BASE}/"


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _company(data: dict[str, Any]) -> str | None:
    name = (data.get("company") or {}).get("name") or data.get("company_title")
    return name if name and not _PLACEHOLDER_RE.search(name) else None


def _names(items: list[dict[str, Any]] | None, key: str = "name") -> list[str] | None:
    return [str(i[key]) for i in items or [] if i.get(key)] or None


def to_vacancy(item: dict[str, Any], detail: dict[str, Any] | None) -> NormalizedVacancy:
    """Map list item (+ detail if loaded) to a vacancy."""
    data = {**item, **(detail or {})}
    salary = data.get("salary") or {}
    grades = [g["name"] for g in data.get("grades") or [] if g.get("name")]
    seniority = next((_SENIORITY[g] for g in grades if g in _SENIORITY), None)
    metadata: dict[str, Any] = {
        "company": _company(data),
        "location": _names(data.get("regions")),
        "work_format": [_WORK_FORMAT[f] for f in data.get("work_format") or [] if f in _WORK_FORMAT]
        or None,
        "seniority": seniority,
        "employment": _EMPLOYMENT.get(data.get("work_type") or ""),
        "english_level": _ENGLISH.get((data.get("english_level") or "").lower()),
        "salary_from": salary.get("min"),
        "salary_to": salary.get("max"),
        "salary_currency": salary.get("currency"),
        "skills": skill_list(_names(data.get("tags"))),
        "tags": _names(data.get("specializations")),
        "hirify.grades": grades or None,
        "hirify.remote_type": data.get("remote_type"),
        "hirify.employee_type": data.get("employee_type") or None,
        "hirify.company_type": data.get("company_type"),
        "hirify.source": data.get("source"),
        "hirify.premium": True if data.get("premium") else None,
        "hirify.tldr": data.get("tldr"),
        "hirify.apply_url": data.get("apply_url"),
        "hirify.linkedin": data.get("linkedin"),
    }
    if salary.get("min") is not None or salary.get("max") is not None:
        # The site leaves the period empty for monthly CIS/EU salaries.
        period = salary.get("salary_period")
        metadata["salary_period"] = period if period in _PERIODS else "month"
    html = (detail or {}).get("text")
    if html:
        html = _PLACEHOLDER_RE.sub("[компания скрыта]", html)
    return NormalizedVacancy(
        external_id=str(data["id"]),
        title=data.get("title") or "(без заголовка)",
        url=f"{BASE}/jobs/{data.get('slug') or data['id']}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=_parse_dt(data.get("created_at")),
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"list": item, "detail": detail},
        is_archived=bool(data.get("is_archived") or data.get("archived_at")),
    )


class HirifyConnector(Connector):
    platform: ClassVar[str] = "hirify"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        marks: dict[str, str] = dict((ctx.cursor or {}).get("updated_at") or {})
        new_marks = dict(marks)
        async with browser_context(ctx) as context:
            page = await context.new_page()

            async def payload(url: str) -> dict[str, Any]:
                await goto(page, url, site="hirify")
                text = await page.evaluate(_NUXT_JS)
                return parse_nuxt_data(text) if text else {}

            # 1. Collect new list items for every preset (stop at the cursor/since/max_items).
            new_items: dict[str, dict[str, Any]] = {}
            for preset_no, params in enumerate(ctx.source.search_params()):
                key = preset_key(params)
                mark = _parse_dt(marks.get(key))
                newest: str | None = None
                for page_no in range(1, MAX_PAGES + 1):
                    if len(new_items) >= ctx.max_items:
                        break
                    data = list_page(await payload(search_url(params, page_no)))
                    if data is None:
                        raise ConnectorError(
                            "hirify: страница поиска не содержит списка вакансий — "
                            "возможно, изменился сайт"
                        )
                    recorder.save(f"list-p{preset_no}-{page_no}", data)
                    items = data["data"]
                    if page_no == 1 and items:
                        newest = items[0].get("updated_at")
                    fresh = 0
                    caught_up = False
                    for item in items:
                        updated = _parse_dt(item.get("updated_at"))
                        if updated and (updated < ctx.since or (mark and updated < mark)):
                            caught_up = True  # everything below was seen or is too old
                            break
                        created = _parse_dt(item.get("created_at"))
                        vid = str(item["id"])
                        if created and created < ctx.since:
                            continue  # old vacancy bumped up by the site
                        if vid in new_items or await ctx.known(vid):
                            continue
                        new_items[vid] = item
                        fresh += 1
                        if len(new_items) >= ctx.max_items:
                            break
                    if (
                        caught_up
                        or (mark is None and fresh == 0)
                        or page_no >= int(data.get("last_page") or 0)
                    ):
                        break
                    await pause()
                # Even when cut by max_items: like telegram, the first run takes only the newest.
                if newest:
                    new_marks[key] = newest
                await pause()
            ctx.log.info("hirify: %d new vacancies to open", len(new_items))

            # 2. Open each new vacancy for the description.
            for i, (vid, item) in enumerate(new_items.items()):
                if i:
                    await pause()
                detail = detail_of(await payload(f"{BASE}/jobs/{item.get('slug') or vid}"), vid)
                if detail is not None:
                    recorder.save(f"detail-{vid}", detail)
                yield to_vacancy(item, detail)
        ctx.set_cursor({"updated_at": new_marks})
