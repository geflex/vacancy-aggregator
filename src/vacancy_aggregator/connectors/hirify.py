"""hirify.me (plan §4.4, spec 003 §4-§5).

Like a person in a browser: open the search page of a preset (`/?<params>`, e.g. `search: python`;
15 cards per page), Ctrl+click each new card — the vacancy page `/jobs/<id>-<slug>` opens in a
new tab — read it, close the tab, turn pages with "Далее". The site is behind an anti-bot that
drops headless browsers (`ERR_HTTP2_PROTOCOL_ERROR`), so it needs the headed Chrome on Xvfb.

Cards show only when a vacancy was *updated* ("20 минут назад"): the feed is sorted by update
time and the site bumps old vacancies every few hours, so a page of known cards does not mean we
caught up. The cursor keeps per preset the newest update time seen; paging stops below it. The
publication date (`datePosted`) and the full description come from the vacancy page's JSON-LD
`JobPosting`; the labelled fields (format, type, grade, English, country) from its DOM. Hidden
company pages have no `JobPosting`: there the date is the header's relative time — but only when
it is not the site's bump ("обновлено…", spec 003 §2). Bumped vacancies older than `max_age` are
remembered in the cursor so they are not opened every run.
"""

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
from urllib.parse import urlencode

from patchright.async_api import Page
from patchright.async_api import TimeoutError as PlaywrightTimeout
from selectolax.lexbor import LexborHTMLParser

from vacancy_aggregator.config.models import WebSource, preset_key
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    GoneError,
    NormalizedVacancy,
    OldIds,
    RunContext,
    StopReason,
    StoredVacancy,
    Visit,
    on_site,
    source_as,
)
from vacancy_aggregator.connectors.browser import (
    Recorder,
    browser_context,
    check_not_blocked,
    pause,
)
from vacancy_aggregator.connectors.htmltext import html_to_text
from vacancy_aggregator.connectors.human import click, open_start, read_pause, vacancy_tab
from vacancy_aggregator.connectors.web_inputs import (
    card_from_input,
    fetched_at,
    web_inputs,
    with_inputs,
)
from vacancy_aggregator.fields import skill_list
from vacancy_aggregator.utils import Range
from vacancy_aggregator.vacancy import WebInputs

BASE = "https://hirify.me"
SERVICE_PARAMS = ("page",)  # set by the collector: dropped from a pasted search URL
# Safety cap per preset when there is no cursor to stop at (15 cards per page).
MAX_PAGES = 20
# Relative times are coarse ("2 часа назад"): the cursor is kept with this margin.
MARK_MARGIN = timedelta(hours=2)

# Selectors in one place: the layout is what breaks first.
CARD = "div.vacancy-card[data-vacancy-id]"
HEADER = "div.vacancy-header"
NEXT_PAGE = re.compile(r"^\s*Далее\s*$")
# Premium vacancies hide the recruiter behind a placeholder: "%hirify_global% is recruiting…".
_PLACEHOLDER_RE = re.compile(r"%hirify_\w+%")
# The header's time of the site's bump ("обновлено 14 минут назад") — not the publication.
_BUMPED = "обновлено"

_AGO_RE = re.compile(
    r"(?:(\d+)\s+)?(минут\w*|час\w*|ден\w*|дн\w*|недел\w*|месяц\w*|год\w*|лет)\s+назад", re.I
)
_AGO_UNITS = {"минут": 60, "час": 3600, "ден": 86400, "дн": 86400, "недел": 7 * 86400,
              "месяц": 30 * 86400, "год": 365 * 86400, "лет": 365 * 86400}  # fmt: skip
_WORK_FORMAT = [("hybrid", "hybrid"), ("гибрид", "hybrid"), ("remote", "remote"),
                ("удал", "remote"), ("onsite", "office"), ("office", "office"),
                ("офис", "office")]  # fmt: skip
_SENIORITY = {"intern": "intern", "junior": "junior", "middle": "middle", "senior": "senior",
              "lead": "lead", "head": "lead"}  # fmt: skip
_EMPLOYMENT = {"fulltime": "full", "parttime": "part", "project": "project",
               "internship": "internship"}  # fmt: skip
_LD_EMPLOYMENT = {"FULL_TIME": "full", "PART_TIME": "part", "CONTRACTOR": "project",
                  "TEMPORARY": "project", "INTERN": "internship"}  # fmt: skip
_ENGLISH = {"a1": "A1", "a2": "A2", "b1": "B1", "b2": "B2", "c1": "C1", "c2": "C2",
            "native": "native"}  # fmt: skip
_PERIODS = {"MONTH": "month", "YEAR": "year", "HOUR": "hour"}
_LABELS = ("Формат работы", "Тип работы", "Грейд", "Английский", "Страна", "Релокация")


def parse_ago(text: str, now: datetime) -> datetime | None:
    """`20 минут назад`, `минуту назад`, `вчера`, `только что` -> datetime; None otherwise."""
    text = text.strip().lower()
    if "только что" in text:
        return now
    if "вчера" in text:
        return now - timedelta(days=1)
    m = _AGO_RE.search(text)
    if not m:
        return None
    unit = next(seconds for prefix, seconds in _AGO_UNITS.items() if m[2].startswith(prefix))
    return now - timedelta(seconds=int(m[1] or 1) * unit)


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass(frozen=True)
class Card:
    external_id: str
    path: str  # /jobs/<id>-<slug>
    title: str
    updated_at: datetime | None
    html: str = field(default="", compare=False, repr=False)  # the node (spec 028 §3.5)


def parse_cards(html: str, now: datetime) -> list[Card]:
    cards = []
    for node in LexborHTMLParser(html).css(CARD):
        link = node.css_first("a.vacancy-card-link") or node.css_first("a[href^='/jobs/']")
        title = node.css_first("h3")
        updated = next(
            (t for n in node.css("*") if (t := parse_ago(n.text(deep=False), now))), None
        )
        cards.append(
            Card(
                external_id=node.attributes.get("data-vacancy-id") or "",
                path=(link.attributes.get("href") or "") if link else "",
                title=title.text().strip() if title else "",
                updated_at=updated,
                html=node.html or "",
            )
        )
    return [c for c in cards if c.external_id.isdigit()]


def _job_posting(tree: LexborHTMLParser) -> dict[str, Any]:
    for node in tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text())
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return {}


def _labelled(tree: LexborHTMLParser) -> dict[str, str]:
    """`<div><div>Формат работы</div><div>remote</div></div>` pairs of the vacancy header."""
    fields: dict[str, str] = {}
    for node in tree.css("div"):
        label = node.text(deep=False).strip()
        if label in _LABELS and label not in fields and node.next is not None:
            value = node.next
            for extra in value.css("span"):  # "+4 еще"
                extra.decompose()
            fields[label] = value.text().strip()
    return fields


def _posted_ago(tree: LexborHTMLParser, now: datetime) -> datetime | None:
    """The header's relative time if it is the publication one (spec 003 §2).

    Hidden-company vacancies come without the JSON-LD `JobPosting`, and their header time has no
    "обновлено" prefix: it is the publication. With the prefix the site shows its bump of the
    vacancy — not the publication, which stays unknown.
    """
    header = tree.css_first(HEADER)
    for node in header.css("div") if header is not None else []:
        own = node.text(deep=False).strip()  # the header's rows have no text of their own
        if (posted := parse_ago(own, now)) is None:
            continue
        # The site's bump is a child span of the same div: "обновлено 14 минут назад".
        if _BUMPED not in node.text().lower():
            return posted
    return None


def _description(tree: LexborHTMLParser) -> tuple[str | None, str | None]:
    """(TL;DR, description HTML) from the "Описание вакансии" block."""
    heading = next((h for h in tree.css("h2") if "Описание вакансии" in h.text()), None)
    box = heading.parent.parent if heading is not None and heading.parent else None
    if box is None:
        return None, None
    blocks = [n for n in box.iter() if n.tag == "div"][1:]  # after the heading row
    tldr = None
    parts = [n for n in blocks[0].iter() if n.tag == "div"] if blocks else []
    if len(parts) == 2 and parts[0].text().strip() == "TL;DR":  # <div>TL;DR</div><div>…</div>
        tldr = parts[1].text().strip()
        blocks = blocks[1:]
    return tldr, (blocks[0].html if blocks else None)


def parse_detail(html: str, now: datetime) -> dict[str, Any] | None:
    """The vacancy page: JSON-LD JobPosting + labelled fields; None if it is not one.

    Some vacancies (hirify.global, hidden company) have no JSON-LD: then the DOM alone, and the
    publication date is the header's relative time counted back from `now` (the page's fetch).
    """
    tree = LexborHTMLParser(html)
    for node in tree.css("script:not([type='application/ld+json']), style"):
        node.decompose()
    posting = _job_posting(tree)
    title = tree.css_first("h1")
    if not posting and title is None:
        return None
    skills = [
        b.text().strip()
        for b in tree.css("button[title]")
        if (b.attributes.get("title") or "").startswith("Поиск вакансий по навыку")
    ]
    company = tree.css_first("a[href*='params=company'] div[title]")
    tldr, description = _description(tree)
    return {
        "title": (title.text().strip() if title else None) or posting.get("title"),
        "posting": posting,
        "published_at": _parse_dt(posting.get("datePosted")) or _posted_ago(tree, now),
        "fields": _labelled(tree),
        "skills": skills,
        "company": company.attributes.get("title") if company else None,
        "tldr": tldr,
        "description_html": description,
        "archived": "эта вакансия в архиве" in (tree.body.text() if tree.body else "").lower(),
    }


def _work_format(text: str) -> list[str] | None:
    text = text.lower()
    found = [fmt for word, fmt in _WORK_FORMAT if word in text]
    return list(dict.fromkeys(found)) or None


def _salary(posting: dict[str, Any]) -> dict[str, Any]:
    salary = posting.get("baseSalary") or {}
    value = salary.get("value") if isinstance(salary, dict) else None
    if not isinstance(value, dict):
        return {}
    low, high = value.get("minValue"), value.get("maxValue")
    if low is None and high is None:
        low = value.get("value")
    if low is None and high is None:
        return {}
    return {
        "salary_from": low,
        "salary_to": high,
        "salary_currency": salary.get("currency"),
        # The site leaves the period empty for monthly CIS/EU salaries.
        "salary_period": _PERIODS.get(str(value.get("unitText") or "").upper(), "month"),
    }


def to_vacancy(card: Card, detail: dict[str, Any]) -> NormalizedVacancy:
    posting, fields = detail["posting"], detail["fields"]
    company = (posting.get("hiringOrganization") or {}).get("name") or detail["company"]
    if company and _PLACEHOLDER_RE.search(company):
        company = None
    grades = [g.strip() for g in fields.get("Грейд", "").lower().split("/") if g.strip()]
    countries = [
        c.get("name") for c in posting.get("applicantLocationRequirements") or [] if c.get("name")
    ] or [c.strip() for c in fields.get("Страна", "").split("/") if c.strip()]
    ld_types = posting.get("employmentType") or []
    employment = _EMPLOYMENT.get(fields.get("Тип работы", "").lower()) or next(
        (_LD_EMPLOYMENT[t] for t in ld_types if t in _LD_EMPLOYMENT), None
    )
    metadata: dict[str, Any] = {
        "company": company,
        "location": countries or None,
        "work_format": _work_format(fields.get("Формат работы", "")),
        "seniority": next((_SENIORITY[g] for g in grades if g in _SENIORITY), None),
        "employment": employment,
        "english_level": _ENGLISH.get(fields.get("Английский", "").lower()),
        **_salary(posting),
        "skills": skill_list(detail["skills"]),
        "hirify.grades": grades or None,
        "hirify.work_format": fields.get("Формат работы") or None,
        "hirify.relocation": fields.get("Релокация") or None,
        "hirify.tldr": detail["tldr"],
    }
    html = posting.get("description") or detail["description_html"]
    if html:
        html = _PLACEHOLDER_RE.sub("[компания скрыта]", html)
    return NormalizedVacancy(
        external_id=card.external_id,
        title=detail["title"] or card.title or "(без заголовка)",
        url=f"{BASE}{card.path}" if card.path else None,
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=detail["published_at"],
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"fields": fields, "employment_type": ld_types or None},
        is_archived=detail["archived"],
    )


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a link to a hirify vacancy page (spec 005 §3)."""
    parts = on_site(url, BASE)
    m = re.fullmatch(r"/jobs/((\d+)(?:-[^/]*)?)/?", parts.path) if parts else None
    return (m.group(2), f"{BASE}/jobs/{m.group(1)}") if m else None


def search_url(params: dict[str, Any], page: int = 1) -> str:
    # Multi-valued filters go comma-joined: `work_format=remote,hybrid`.
    query = {k: ",".join(map(str, v)) if isinstance(v, list) else v for k, v in params.items()}
    if page > 1:
        query["page"] = page
    return f"{BASE}/?{urlencode(query)}" if query else f"{BASE}/"


def from_inputs(inputs: WebInputs) -> NormalizedVacancy | None:
    """The vacancy from its input data (spec 028 §3.5); None if the page is not a vacancy."""
    detail = parse_detail(inputs["detail"], fetched_at(inputs))
    card = card_from_input(Card, inputs, lambda html: parse_cards(html, fetched_at(inputs)))
    if detail is None or card is None:
        return None
    return with_inputs(to_vacancy(card, detail), inputs)


class HirifyFeedScraper:
    def __init__(
        self,
        ctx: RunContext,
        page: Page,
        recorder: Recorder,
        seen: set[str],
        old: OldIds,
        mark: datetime | None,
        preset_no: int,
    ) -> None:
        self._ctx = ctx
        self._page = page
        self._recorder = recorder
        self._seen = seen
        self._old = old
        self._preset_no = preset_no
        self._mark = mark
        self.stop_reason: StopReason | None = None
        self.newest: datetime | None = None
        self._pages = Range(MAX_PAGES)

    @property
    def page_no(self) -> int:
        return self._pages.current

    async def __aiter__(self) -> AsyncIterator[NormalizedVacancy]:
        ctx, page = self._ctx, self._page

        for page_no in self._pages:
            html = await page.content()
            self._recorder.save_page(f"list-p{self._preset_no}-{page_no}.html", html)
            cards = parse_cards(html, datetime.now(UTC))
            if not cards:
                if page_no or "не найдено" in html.lower():
                    self.stop_reason = StopReason.CAUGHT_UP
                    return
                await check_not_blocked(page, "hirify")
                raise ConnectorError(
                    "hirify: на странице поиска нет карточек вакансий — возможно, изменился сайт"
                )
            if not page_no:
                self.newest = max((c.updated_at for c in cards if c.updated_at), default=None)

            fresh = 0
            for card in cards:
                updated = card.updated_at
                if updated and (updated < ctx.since or (self._mark and updated < self._mark)):
                    self.stop_reason = (
                        StopReason.CAUGHT_UP
                    )  # everything below was seen or is too old
                    return
                vid = card.external_id
                if vid in self._seen or vid in self._old:
                    continue
                visit = await ctx.visit(vid, card.title, None)
                if visit is Visit.KNOWN:
                    continue
                fresh += 1  # new: the page is not caught up yet
                self._seen.add(vid)
                vacancy = await self._open(card)
                if vacancy.published_at and vacancy.published_at < ctx.since:
                    self._old.add(vid, vacancy.published_at)  # an old vacancy bumped up by the site
                    continue
                yield vacancy

                if len(self._seen) >= ctx.max_items:
                    self.stop_reason = StopReason.MAX_ITEMS
                    return

            if self._mark is None and not fresh:
                self.stop_reason = StopReason.CAUGHT_UP
                break
            if self._pages.is_last_iteration:
                self.stop_reason = StopReason.MAX_PAGES
                return
            if not await self._next_page(cards):
                self.stop_reason = StopReason.NO_NEXT_PAGE
                return

    async def _open(self, card: Card) -> NormalizedVacancy:
        """Ctrl+click the card's title (inside its link): the vacancy opens in a new tab."""
        page = self._page

        def partial(msg: str, err: Exception | None) -> NormalizedVacancy:
            return self._ctx.partial_vacancy(
                card.external_id, card.title, f"{BASE}{card.path}", msg, err
            )

        await pause()
        link = page.locator(f'{CARD}[data-vacancy-id="{card.external_id}"] h3')
        if not await link.count():
            return partial("vacancy is no longer in the feed", None)
        try:
            async with vacancy_tab(page, link.first) as tab:
                try:
                    await tab.locator("h1").first.wait_for(timeout=20_000)
                except PlaywrightTimeout as exc:
                    await check_not_blocked(tab, "hirify")
                    return partial("no title", exc)
                html = await tab.content()
                self._recorder.save_page(f"detail-{card.external_id}.html", html)
                vacancy = from_inputs(web_inputs("hirify", card.external_id, html, card))
                if vacancy is None:
                    await check_not_blocked(tab, "hirify")
                    return partial("no details on a page", None)
                await read_pause(len(vacancy.description_text or ""))
                return vacancy
        except PlaywrightTimeout as exc:
            return partial("vacancy did not open", exc)

    async def _next_page(self, cards: list[Card]) -> bool:
        page = self._page
        button = page.locator("button, a").filter(has_text=NEXT_PAGE)
        if not await button.count() or not await button.first.is_enabled():
            self._ctx.log.info("No 'next page' button found")
            return False
        await pause()
        self._ctx.log.info("Clicking the 'next page' button")
        await click(page, button.first)
        first = cards[0].external_id
        await page.wait_for_function(
            f"""() => {{
                const c = document.querySelector('{CARD}');
                return c && c.getAttribute('data-vacancy-id') !== {first!r};
            }}""",
            timeout=20_000,
        )
        return True


class HirifyConnector(Connector):
    platform: ClassVar[str] = "hirify"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        cursor = ctx.cursor or {}
        marks: dict[str, str] = dict(cursor.get("updated_at") or {})
        old = OldIds(cursor, ctx.since)
        seen: set[str] = set()
        async with browser_context(ctx) as page:
            for preset_no, params in enumerate(source_as(ctx, WebSource).search_params()):
                if len(seen) >= ctx.max_items:
                    break
                if preset_no:
                    await pause()
                key = preset_key(params)
                mark = _parse_dt(marks.get(key))
                await open_start(page, search_url(params), site="hirify")
                feed = HirifyFeedScraper(ctx, page, recorder, seen, old, mark, preset_no)
                async for vacancy in feed:
                    yield vacancy
                if feed.stop_reason:
                    ctx.log.info(
                        "Parsing stopped on page %s. Reason: %s", feed.page_no, feed.stop_reason
                    )

                # Even when cut by max_items: like telegram, the first run takes only the newest.
                if feed.newest:
                    marks[key] = (feed.newest - MARK_MARGIN).isoformat()

        ctx.set_cursor({"updated_at": marks, "old": old.dump()})

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        if not vacancy.url:
            raise ConnectorError("hirify: у вакансии нет ссылки")
        path = vacancy.url.removeprefix(BASE)
        async with browser_context(ctx) as page:
            response = await open_start(page, vacancy.url, site="hirify")
            html = await page.content()
        detail = parse_detail(html, datetime.now(UTC))
        if detail is None or not detail["title"]:
            if response is not None and response.status in (404, 410):
                raise GoneError(f"hirify: вакансия {vacancy.external_id} — HTTP {response.status}")
            return None
        card = Card(vacancy.external_id, path, vacancy.title, None)
        return from_inputs(web_inputs("hirify", card.external_id, html, card))
