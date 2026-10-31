"""talanto.work (plan §4.4, spec 003 §4-§5).

Like a person in a browser: open the search page of a preset (`/?<params>`, e.g. `q: python`),
Ctrl+click each new card — the vacancy page `/jobs/<uuid>` opens in a new tab — read it, close
the tab, turn pages with the "next page" arrow of the pagination.

The feed is sorted by when talanto picked a vacancy up, while its date ("7 дн. назад", on the
vacancy page only) is the original publication: old vacancies keep appearing on top, so the date
cannot end the paging. Paging stops at a page without new cards or after `MAX_PAGES`; vacancies
older than `max_age` are skipped and remembered in the cursor so they are not reopened. Use the
site's own filter to keep the feed short, e.g. `params: {period: week}` (day, week, month...).
The vacancy page has the company, the line "Полная · Middle · Удалённо · City", skills, salary
and the description; no JSON-LD. (The previous connector read the site's JSON API and saw a
single item: the site changed what it loads — 2026-10-27.)
"""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
from urllib.parse import urlencode

from patchright.async_api import Page
from patchright.async_api import TimeoutError as PlaywrightTimeout
from selectolax.lexbor import LexborHTMLParser, LexborNode

from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
    StoredVacancy,
    on_site,
)
from vacancy_aggregator.connectors.browser import (
    Recorder,
    browser_context,
    check_not_blocked,
    pause,
)
from vacancy_aggregator.connectors.htmltext import html_to_text
from vacancy_aggregator.connectors.human import click, open_start, read_pause, vacancy_tab
from vacancy_aggregator.domain.fields import skill_list

BASE = "https://talanto.work"
MAX_PAGES = 10  # per preset, 24 cards each
OLD_IDS_KEPT = 1000

# Selectors in one place: the layout is what breaks first.
CARD_LINK = "article > a[href^='/jobs/']"
NEXT_PAGE = "nav[aria-label='Пагинация'] button[aria-label='Следующая страница']"
_UUID_RE = re.compile(r"/jobs/([0-9a-f-]{36})")

_AGO_RE = re.compile(r"(\d+)\s*(мин|ч|час|дн|д|нед|мес|г|лет)\w*\.?\s+назад", re.I)
_AGO_UNITS = {"мин": 60, "ч": 3600, "час": 3600, "дн": 86400, "д": 86400, "нед": 7 * 86400,
              "мес": 30 * 86400, "г": 365 * 86400, "лет": 365 * 86400}  # fmt: skip
_EMPLOYMENT = {"полная": "full", "частичная": "part", "проектная": "project",
               "проект": "project", "контракт": "project", "стажировка": "internship"}  # fmt: skip
_SENIORITY = {"intern": "intern", "junior": "junior", "middle": "middle", "senior": "senior",
              "lead": "lead"}  # fmt: skip
_WORK_FORMAT = {"удалённо": "remote", "удаленно": "remote", "гибрид": "hybrid", "офис": "office"}
_CURRENCY = {"$": "USD", "€": "EUR", "₽": "RUB", "£": "GBP", "₸": "KZT", "Br": "BYN"}
_SALARY_RE = re.compile(
    r"(?:(?P<pre>от|до)\s*)?(?P<a>\d[\d\s]*)(?:\s*[–-]\s*(?P<b>\d[\d\s]*))?"
    r"\s*(?P<cur>[$€₽£₸]|Br|[A-Z]{3}\b)",
    re.I,
)


def parse_ago(text: str, now: datetime) -> datetime | None:
    """`7 дн. назад`, `3 ч. назад`, `15 мин. назад`, `вчера`, `только что` -> datetime."""
    text = text.strip().lower()
    if "только что" in text or text == "сейчас":
        return now
    if "вчера" in text:
        return now - timedelta(days=1)
    m = _AGO_RE.search(text)
    if not m:
        return None
    return now - timedelta(seconds=int(m[1]) * _AGO_UNITS[m[2].lower()])


def parse_salary(text: str) -> dict[str, Any]:
    """`2 975 – 3 967$`, `от 2 318$`, `До 220 000 ₽`, `33 333 – 50 000 INR` -> monthly fields."""
    m = _SALARY_RE.search(text.replace(" ", " ").replace(" ", " "))
    if not m:
        return {}
    a = int(re.sub(r"\s", "", m["a"]))
    b = int(re.sub(r"\s", "", m["b"])) if m["b"] else None
    low, high = (None, a) if (m["pre"] or "").lower() == "до" else (a, b)
    return {
        "salary_from": low,
        "salary_to": high,
        "salary_currency": _CURRENCY.get(m["cur"], m["cur"].upper()),
        "salary_period": "month",
    }


@dataclass(frozen=True)
class Card:
    external_id: str
    path: str
    label: str  # "Company: Title"


def parse_cards(html: str) -> list[Card]:
    cards = []
    for link in LexborHTMLParser(html).css(CARD_LINK):
        href = link.attributes.get("href") or ""
        m = _UUID_RE.search(href)
        if m:
            cards.append(Card(m.group(1), href, link.attributes.get("aria-label") or ""))
    return list({c.external_id: c for c in cards}.values())


def _meta(line: str) -> dict[str, Any]:
    """`Полная · Middle · Офис · Новосибирск +1` -> employment, seniority, format, location."""
    out: dict[str, Any] = {"location": []}
    for part in (p.strip() for p in re.split(r"[·•]", line) if p.strip()):
        low = part.lower()
        if low in _EMPLOYMENT:
            out["employment"] = _EMPLOYMENT[low]
        elif low in _SENIORITY:
            out["seniority"] = _SENIORITY[low]
        elif low in _WORK_FORMAT:
            out.setdefault("work_format", []).append(_WORK_FORMAT[low])
        else:
            out["location"].append(re.sub(r"\s*\+\d+$", "", part))
    return out


def parse_detail(html: str, now: datetime) -> dict[str, Any] | None:
    """The vacancy page; None if it is not one."""
    tree = LexborHTMLParser(html)
    title = tree.css_first("h1")
    if title is None or title.parent is None:
        return None
    # <div><div><span>7 дн. назад</span></div><div><div>company</div><h1/></div><div>meta</div>…
    header: LexborNode | None = title.parent.parent
    spans = [s.text().strip() for s in header.css("span")] if header else []
    published = next((t for s in spans if (t := parse_ago(s, now))), None)
    company = None
    if title.prev is not None:
        names = [s.text().strip() for s in title.prev.css("span:not([aria-hidden]), a")]
        company = next((n for n in names if n), None)
    meta = title.parent.next
    skills = [s.attributes.get("title") or "" for s in header.css("span[title]")] if header else []
    salary = header.css_first("span[tabindex]") if header else None
    heading = next((h for h in tree.css("h2") if h.text().strip() == "Описание вакансии"), None)
    description = heading.next if heading is not None else None
    return {
        "title": title.text().strip(),
        "company": company,
        "published_at": published,
        "meta": meta.text().strip() if meta is not None else "",
        "skills": [s for s in skills if s],
        "salary": salary.text().strip() if salary else None,
        "description_html": description.html if description is not None else None,
    }


def to_vacancy(card: Card, detail: dict[str, Any]) -> NormalizedVacancy:
    meta = _meta(detail["meta"])
    company = detail["company"]
    metadata: dict[str, Any] = {
        # Locked (premium) vacancies come with a masked company: "•••••".
        "company": company if company and company.strip("•· ") else None,
        "location": meta["location"] or None,
        "work_format": meta.get("work_format"),
        "seniority": meta.get("seniority"),
        "employment": meta.get("employment"),
        **parse_salary(detail["salary"] or ""),
        "skills": skill_list(detail["skills"]),
        "talanto.meta": detail["meta"] or None,
    }
    html = detail["description_html"]
    return NormalizedVacancy(
        external_id=card.external_id,
        title=detail["title"] or "(без заголовка)",
        url=f"{BASE}/jobs/{card.external_id}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=detail["published_at"],
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"meta": detail["meta"], "salary": detail["salary"]},
    )


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a link to a talanto vacancy page (spec 005 §3)."""
    parts = on_site(url, BASE)
    m = re.fullmatch(r"/jobs/([0-9a-f-]{36})/?", parts.path) if parts else None
    return (m.group(1), f"{BASE}/jobs/{m.group(1)}") if m else None


def search_url(params: dict[str, Any]) -> str:
    return f"{BASE}/?{urlencode(params, doseq=True)}" if params else f"{BASE}/"


class TalantoConnector(Connector):
    platform: ClassVar[str] = "talanto"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        old_ids: list[str] = list((ctx.cursor or {}).get("old") or [])
        old = set(old_ids)
        seen: set[str] = set()
        async with browser_context(ctx) as page:
            for preset_no, params in enumerate(ctx.source.search_params()):
                if len(seen) >= ctx.max_items:
                    break
                if preset_no:
                    await pause()
                await open_start(page, search_url(params), site="talanto")
                page_no = 0
                while True:
                    html = await page.content()
                    recorder.save_page(f"list-p{preset_no}-{page_no}.html", html)
                    cards = parse_cards(html)
                    if not cards:
                        if page_no or "не найден" in html.lower():  # "Вакансии не найдены"
                            break
                        await check_not_blocked(page, "talanto")
                        raise ConnectorError(
                            "talanto: на странице поиска нет карточек вакансий — "
                            "возможно, изменился сайт"
                        )
                    fresh = 0
                    for card in cards:
                        vid = card.external_id
                        if vid in seen or vid in old or await ctx.known(vid):
                            continue
                        seen.add(vid)
                        fresh += 1
                        vacancy = await self._open(page, card, ctx, recorder)
                        if vacancy is None:
                            continue
                        if vacancy.published_at and vacancy.published_at < ctx.since:
                            old.add(vid)
                            old_ids.append(vid)
                            continue
                        yield vacancy
                        if len(seen) >= ctx.max_items:
                            break
                    # A page without new cards means we caught up.
                    if not fresh or len(seen) >= ctx.max_items or page_no + 1 >= MAX_PAGES:
                        break
                    if not await self._next_page(page, cards):
                        break
                    page_no += 1
        ctx.set_cursor({"old": old_ids[-OLD_IDS_KEPT:]})

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        url = vacancy.url or f"{BASE}/jobs/{vacancy.external_id}"
        async with browser_context(ctx) as page:
            await open_start(page, url, site="talanto")
            detail = parse_detail(await page.content(), datetime.now(UTC))
        if detail is None:
            return None
        card = Card(vacancy.external_id, f"/jobs/{vacancy.external_id}", vacancy.title)
        return to_vacancy(card, detail)

    async def _open(
        self, page: Page, card: Card, ctx: RunContext, recorder: Recorder
    ) -> NormalizedVacancy | None:
        """Ctrl+click the card's title: the vacancy opens in a new tab; read it and close the tab.

        The title, not the company link: the card's text lets clicks through to the card's link.
        """
        await pause()
        link = page.locator(f'article:has(> a[href="{card.path}"]) h3')
        if not await link.count():
            ctx.log.warning(
                "talanto: vacancy %s is no longer in the list, skipped", card.external_id
            )
            return None
        try:
            async with vacancy_tab(page, link.first) as tab:
                try:
                    await tab.locator("h1").first.wait_for(timeout=20_000)
                except PlaywrightTimeout:
                    await check_not_blocked(tab, "talanto")
                    ctx.log.warning("talanto: no details on %s", tab.url)
                    return None
                html = await tab.content()
                recorder.save_page(f"detail-{card.external_id}.html", html)
                detail = parse_detail(html, datetime.now(UTC))
                vacancy = to_vacancy(card, detail) if detail else None
                if vacancy is None:
                    await check_not_blocked(tab, "talanto")
                    ctx.log.warning("talanto: no details on %s", tab.url)
                    return None
                await read_pause(len(vacancy.description_text or ""))
                return vacancy
        except PlaywrightTimeout:
            ctx.log.warning("talanto: vacancy %s did not open, skipped", card.external_id)
            return None

    async def _next_page(self, page: Page, cards: list[Card]) -> bool:
        button = page.locator(NEXT_PAGE)
        if not await button.count() or not await button.first.is_enabled():
            return False
        await pause()
        await click(page, button.first)
        await page.wait_for_function(
            f"""() => {{
                const a = document.querySelector("{CARD_LINK}");
                return a && a.getAttribute('href') !== {cards[0].path!r};
            }}""",
            timeout=20_000,
        )
        return True
