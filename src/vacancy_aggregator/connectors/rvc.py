"""rvc.global (plan §4.4, spec 003 §4-§5).

Like a person in a browser: open the search page of a preset (`app.rvc.global/jobs?<params>`,
newest first), click every new card — the app shows the vacancy in a side panel and puts
`job=<maskedId>` into the URL, no page load — read it from the DOM, then turn the page with
"Next" (or "Load more" when there is no pagination). The list shows 15 cards per page.

Cards carry the masked id `<company>-<title>-<numeric id>` and a relative age ("2d 14h ago");
the panel has the title, company and industry, arrangement, employment type, track, location,
salary, the description and required skills/languages. The numeric id is the external id.
"""

import contextlib
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlencode

from patchright.async_api import Error as PlaywrightError
from patchright.async_api import Page
from patchright.async_api import TimeoutError as PlaywrightTimeout
from selectolax.lexbor import LexborHTMLParser, LexborNode

from vacancy_aggregator.config.models import WebSource
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    GoneError,
    NormalizedVacancy,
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
from vacancy_aggregator.connectors.human import click, open_start, read_pause
from vacancy_aggregator.connectors.web_inputs import (
    card_from_input,
    fetched_at,
    web_inputs,
    with_inputs,
)
from vacancy_aggregator.fields import seniority_from_title, skill_list
from vacancy_aggregator.vacancy import WebInputs

BASE = "https://app.rvc.global"

# Selectors in one place: the layout is what breaks first.
CARD = "article[data-testid=job-card]"
DETAIL = "[data-testid=desktop-job-detail]"
DETAIL_TITLE = "[data-testid=detail-title]"
COOKIE_DECLINE = "[data-testid=cookie-banner] button:has-text('Decline')"

_AGO_RE = re.compile(r"(\d+)\s*(mo|y|w|d|h|m)\b", re.I)
_AGO_UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400, "mo": 30 * 86400, "y": 365 * 86400}
_ID_RE = re.compile(r"-(\d+)$")
_SALARY_RE = re.compile(
    r"(?P<from>[\d.,]+)\s*(?P<fk>k)?(?:\s*[-–]\s*\D*?(?P<to>[\d.,]+)\s*(?P<tk>k)?)?"
    r"\s*(?P<cur>[A-Z]{3})?\s*/\s*(?P<per>yr|year|mo|month|hr|hour)",
    re.I,
)
_PERIOD = {"yr": "year", "year": "year", "mo": "month", "month": "month", "hr": "hour",
           "hour": "hour"}  # fmt: skip
_EMPLOYMENT = {"full time": "full", "part time": "part", "contract": "project",
               "freelance": "project", "internship": "internship"}  # fmt: skip


def parse_ago(text: str, now: datetime) -> datetime | None:
    """`2d 14h ago` -> now - 2 days 14 hours; `just now` -> now; None if not a relative age."""
    text = text.strip().lower()
    if "just now" in text or text == "now":
        return now
    parts = _AGO_RE.findall(text)
    if not parts or "ago" not in text:
        return None
    return now - timedelta(seconds=sum(int(n) * _AGO_UNITS[u.lower()] for n, u in parts))


def parse_salary(text: str) -> dict[str, Any]:
    """`$169k - $216k USD/yr`, `$40 - $60 USD/hr` -> salary fields (spec §5.2)."""
    m = _SALARY_RE.search(text.replace(" ", " "))
    if not m:
        return {}

    def number(value: str | None, k: str | None) -> float | None:
        if not value:
            return None
        n = float(value.replace(",", ""))
        n = n * 1000 if k else n
        return int(n) if n.is_integer() else n

    return {
        "salary_from": number(m["from"], m["fk"]),
        "salary_to": number(m["to"], m["tk"]),
        "salary_currency": (m["cur"] or "").upper() or None,
        "salary_period": _PERIOD[m["per"].lower()],
    }


@dataclass(frozen=True)
class Card:
    masked_id: str
    external_id: str
    title: str
    published_at: datetime | None
    html: str = field(default="", compare=False, repr=False)  # the node (spec 028 §3.5)

    @property
    def url(self) -> str:
        return f"{BASE}/vacancy/view/{self.masked_id}"


def parse_cards(html: str, now: datetime) -> list[Card]:
    cards = []
    for node in LexborHTMLParser(html).css(CARD):
        masked = node.attributes.get("data-job-masked-id") or ""
        match = _ID_RE.search(masked)
        if not match:
            continue
        title = node.css_first("h3")
        ago = next((d.text() for d in node.css("div") if "ago" in d.text(deep=False)), "")
        cards.append(
            Card(
                masked_id=masked,
                external_id=match.group(1),
                title=(title.attributes.get("title") or title.text()).strip() if title else "",
                published_at=parse_ago(ago, now),
                html=node.html or "",
            )
        )
    return cards


def _section(root: LexborNode, heading: str) -> LexborNode | None:
    for h3 in root.css("h3"):
        if h3.text().strip().lower() == heading.lower():
            return h3.parent
    return None


def _chips(track: LexborNode | None) -> dict[str, str]:
    """Chips next to the track, keyed by their icon (`bank`, `clock-circle`, `environment`)."""
    chips: dict[str, str] = {}
    if track is None or track.parent is None:
        return chips
    for chip in track.parent.iter():
        icon = chip.css_first("[role=img]")
        text = chip.text().strip()
        if icon is not None:
            chips[icon.attributes.get("aria-label") or ""] = text
        elif chip is not track and re.search(r"/\s*(yr|year|mo|month|hr|hour)\b", text):
            chips["salary"] = text
    return chips


def parse_detail(html: str, now: datetime) -> dict[str, Any] | None:
    """The vacancy in the side panel (or on its own page); None if there is none."""
    tree = LexborHTMLParser(html)
    root = tree.css_first(DETAIL) or tree.body
    title = root.css_first(DETAIL_TITLE) if root is not None else None
    if root is None or title is None:
        return None
    company_line = root.css_first("[data-testid=detail-company-line]")
    # <span>Company</span><span><span> | </span>Industry</span>
    parts = [n for n in company_line.iter() if n.tag == "span"] if company_line else []
    company = parts[0] if parts else None
    industry = parts[1] if len(parts) > 1 else None
    track = root.css_first("[data-testid=detail-contribution-track]")
    chips = _chips(track)
    description = root.css_first(".vacancy-description")
    skills = _section(root, "Required Skills")
    languages = _section(root, "Required Languages")
    published = root.css_first("[data-testid=detail-published-ago]")
    return {
        "title": title.text().strip(),
        "company": company.text(deep=False).strip() if company else None,
        "industry": industry.text().replace("|", "").strip() if industry else None,
        "published_at": parse_ago(published.text(), now) if published else None,
        # The arrangement icon varies (bank, cloud, home...); clock = employment, pin = place.
        "arrangement": next(
            (v for k, v in chips.items() if k not in ("clock-circle", "environment", "salary")),
            None,
        ),
        "employment": chips.get("clock-circle"),
        "location": chips.get("environment"),
        "salary": chips.get("salary"),
        "track": track.text().strip() if track else None,
        "description_html": description.html if description else None,
        "skills": [s.text().strip() for s in skills.css("span")] if skills else [],
        "languages": (
            [re.sub(r"^\W+", "", p.text()).strip() for p in languages.css("p")] if languages else []
        ),
        "archived": _archived(tree, description),
    }


def _archived(tree: LexborHTMLParser, description: LexborNode | None) -> bool:
    """A gone vacancy has no vacancy text, only the message (spec 036 §5.2).

    `This posting may no longer be available.` is a warning on a live old posting, not an archive:
    RVC shows it above the full description (vacancies 614446, 620357 in dev)."""
    if description is not None:
        return False
    text = tree.body.text().lower() if tree.body else ""
    return "the vacancy was closed or removed" in text


def _work_format(arrangement: str | None) -> list[str] | None:
    text = (arrangement or "").lower()
    if "hybrid" in text:
        return ["hybrid"]
    if "remote" in text:
        return ["remote"]
    if "on-site" in text or "onsite" in text or "office" in text:
        return ["office"]
    return None


def to_vacancy(card: Card, detail: dict[str, Any]) -> NormalizedVacancy:
    title = detail["title"] or card.title
    metadata: dict[str, Any] = {
        "company": detail["company"],
        "location": [detail["location"]] if detail["location"] else None,
        "work_format": _work_format(detail["arrangement"]),
        "employment": _EMPLOYMENT.get((detail["employment"] or "").lower()),
        "seniority": seniority_from_title(title),
        **parse_salary(detail["salary"] or ""),
        "skills": skill_list(detail["skills"]),
        "rvc.work_arrangement": detail["arrangement"],
        "rvc.industry": detail["industry"],
        "rvc.track": detail["track"],
        "rvc.languages": detail["languages"] or None,
    }
    html = detail["description_html"]
    raw = {k: v for k, v in detail.items() if k not in ("description_html", "published_at")}
    return NormalizedVacancy(
        external_id=card.external_id,
        title=title,
        url=card.url,
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=detail["published_at"] or card.published_at,  # both to the minute/hour
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"masked_id": card.masked_id, **raw},
        is_archived=detail["archived"],
    )


def _query_value(value: Any) -> str:
    if isinstance(value, list):
        return ",".join(map(str, value))
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a link to an rvc vacancy: its page or the list with
    `job=<maskedId>` (spec 005 §3). Not `api.rvc.global/r/out/...`: see `is_redirect`."""
    parts = on_site(url, BASE)
    if parts is None or (parts.hostname or "").startswith("api."):
        return None
    m = re.fullmatch(r"/vacancy/view/([^/]*-(\d+))/?", parts.path)
    masked = m.group(1) if m else parse_qs(parts.query).get("job", [""])[0]
    m = re.fullmatch(r"[^/]*-(\d+)", masked)
    return (m.group(1), f"{BASE}/vacancy/view/{masked}") if m else None


def is_redirect(url: str) -> bool:
    """`api.rvc.global/r/out/<id>`: an outbound link of rvc, to its own vacancy page or to another
    site (spec 005 §3)."""
    parts = on_site(url, BASE)
    host = (parts.hostname or "") if parts else ""
    return parts is not None and host.startswith("api.") and parts.path.startswith("/r/out/")


def search_url(params: dict[str, Any]) -> str:
    query = {k: _query_value(v) for k, v in params.items()}
    return f"{BASE}/jobs?{urlencode(query)}" if query else f"{BASE}/jobs"


def masked_id_of(vacancy: StoredVacancy) -> str | None:
    """The masked id of a stored vacancy (raw of either connector version, or its URL)."""
    raw = vacancy.raw or {}
    masked = raw.get("masked_id") or (raw.get("list") or {}).get("maskedId")
    if not masked and vacancy.url:
        m = re.search(r"/vacancy/view/([^/?#]+)", vacancy.url)
        masked = m.group(1) if m else None
    return masked


def from_inputs(inputs: WebInputs) -> NormalizedVacancy | None:
    """The vacancy from its input data (spec 028 §3.5); None if the page shows no vacancy."""
    now = fetched_at(inputs)
    detail = parse_detail(inputs["detail"], now)
    card = card_from_input(Card, inputs, lambda html: parse_cards(html, now))
    if detail is None or card is None:
        return None
    return with_inputs(to_vacancy(card, detail), inputs)


class RvcFeedScraper:
    def __init__(
        self,
        ctx: RunContext,
        page: Page,
        recorder: Recorder,
        seen: set[str],
        preset_no: int,
    ) -> None:
        self._ctx = ctx
        self._page = page
        self._recorder = recorder
        self._seen = seen
        self._preset_no = preset_no
        self._next_broken = False
        self.stop_reason: StopReason | None = None
        self.page_no = 0

    async def __aiter__(self) -> AsyncIterator[NormalizedVacancy]:
        ctx, page = self._ctx, self._page
        while True:
            html = await page.content()
            self._recorder.save_page(f"list-p{self._preset_no}-{self.page_no}.html", html)
            cards = parse_cards(html, datetime.now(UTC))
            if not cards:
                # Newest first: a page without new or in-window cards means we caught up.
                if not self.page_no and re.search(r">\s*0\s+jobs\s*<", html):
                    self.stop_reason = StopReason.NO_CARDS
                    return
                raise ConnectorError(
                    "rvc: на странице поиска нет карточек вакансий — возможно, изменился сайт"
                )

            fresh = 0
            for card in cards:
                if card.published_at and card.published_at < ctx.since:
                    self.stop_reason = StopReason.CAUGHT_UP
                    return
                if card.external_id in self._seen:
                    continue
                visit = await ctx.visit(card.external_id, card.title, card.published_at)
                if visit is Visit.KNOWN:
                    continue
                fresh += 1  # new: the page is not caught up yet
                self._seen.add(card.external_id)
                vacancy = await self._open(card)
                yield vacancy
                if len(self._seen) >= ctx.max_items:
                    self.stop_reason = StopReason.MAX_ITEMS
                    return

            if not fresh:
                self.stop_reason = StopReason.CAUGHT_UP
                return
            if not await self._next_page(cards):
                self.stop_reason = StopReason.NO_NEXT_PAGE
                return
            self.page_no += 1

    async def _open(self, card: Card) -> NormalizedVacancy:
        """Click the card; the side panel shows the vacancy and the URL gets `job=<maskedId>`."""

        page = self._page

        def partial(msg: str, err: Exception | None) -> NormalizedVacancy:
            return self._ctx.partial_vacancy(
                card.external_id, card.title, card.url, msg, err, card.published_at
            )

        await pause()
        try:
            await click(page, page.locator(f'{CARD}[data-job-masked-id="{card.masked_id}"]'))
            await page.wait_for_url(re.compile(f"job={re.escape(card.masked_id)}"), timeout=15_000)
            await (
                page.locator(DETAIL_TITLE).filter(has_text=card.title[:40]).wait_for(timeout=15_000)
            )
        except ConnectorError:
            raise
        except Exception as exc:
            await check_not_blocked(page, "rvc")
            if "/vacancy/view/" in page.url:  # the app opened the full page: back to the list
                await page.go_back()
            return partial("vacancy did not open", exc)
        html = await page.content()
        self._recorder.save_page(f"detail-{card.external_id}.html", html)
        vacancy = from_inputs(web_inputs("rvc", card.external_id, html, card))
        if vacancy is None:
            return partial("no details on a page", None)
        await read_pause(len(vacancy.description_html or ""))
        return vacancy

    async def _next_page(self, cards: list[Card]) -> bool:
        """'Next' in the pagination, else 'Load more'; waits for the new cards.

        After hydration the site's pagination links may only change the URL and keep the list
        (seen 2026-10-27) — a person would then press "Load more", and so do we for the rest of
        the run.
        """
        page, logger = self._page, self._ctx.log

        first = cards[0].masked_id
        count = await page.locator(CARD).count()
        next_button = page.locator("button, a").filter(has_text=re.compile(r"^\s*Next\s*$"))
        next_button_found = await next_button.count()

        if self._next_broken:
            logger.info("'next page' button is broken, using 'Load more'")
        elif not next_button_found:
            logger.info("No 'next page' button found, using 'Load more'")

        if not self._next_broken and await next_button.count():
            await pause()
            logger.info("Clicking the 'next page' button")
            await click(page, next_button.first)
            try:
                await page.wait_for_function(
                    f"""() => {{
                        const c = document.querySelector('{CARD}');
                        return c && c.getAttribute('data-job-masked-id') !== {first!r};
                    }}""",
                    timeout=10_000,
                )
                return True
            except PlaywrightTimeout:
                logger.info("rvc: the pagination did not change the list, using 'Load more'")
                self._next_broken = True
        more = page.locator("button").filter(has_text=re.compile(r"Load more", re.I))
        if await more.count():
            await pause()
            logger.info("Clicking the 'Load more' button")
            await click(page, more.first)
            await page.wait_for_function(
                f"() => document.querySelectorAll('{CARD}').length > {count}", timeout=20_000
            )
            return True
        else:
            logger.info("No 'Load more' button found")
        return False


class RvcConnector(Connector):
    platform: ClassVar[str] = "rvc"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        seen: set[str] = set()
        self._next_broken = False
        async with browser_context(ctx) as page:
            for preset_no, params in enumerate(source_as(ctx, WebSource).search_params()):
                if len(seen) >= ctx.max_items:
                    break
                if preset_no:
                    await pause()
                await open_start(page, search_url(params), site="rvc")
                await self._dismiss_cookies(page)
                feed = RvcFeedScraper(ctx, page, recorder, seen, preset_no)
                async for vacancy in feed:
                    yield vacancy
                if feed.stop_reason:
                    ctx.log.info(
                        "Parsing stopped on page %s. Reason: %s", feed.page_no, feed.stop_reason
                    )

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        """The site's own link to a vacancy: the list with `job=<maskedId>` in the side panel."""
        masked = masked_id_of(vacancy)
        if not masked:
            raise ConnectorError("rvc: у вакансии нет идентификатора площадки")
        async with browser_context(ctx) as page:
            url = f"{BASE}/jobs?{urlencode({'job': masked})}"
            response = await open_start(page, url, site="rvc")
            await self._dismiss_cookies(page)
            try:
                await page.locator(DETAIL_TITLE).first.wait_for(timeout=20_000)
            except PlaywrightTimeout:
                if response is not None and response.status in (404, 410):
                    raise GoneError(
                        f"rvc: вакансия {vacancy.external_id} — HTTP {response.status}"
                    ) from None
                return None
            # The site redirects to the vacancy page `/vacancy/view/<maskedId>` (same markup) or,
            # for an unknown job, drops it and shows the list.
            if masked not in page.url:
                if response is not None and response.status in (404, 410):
                    raise GoneError(
                        f"rvc: вакансия {vacancy.external_id} — HTTP {response.status}"
                    ) from None
                return None
            html = await page.content()
        card = Card(masked, vacancy.external_id, vacancy.title, None)
        return from_inputs(web_inputs("rvc", card.external_id, html, card))

    async def _dismiss_cookies(self, page: Page) -> None:
        """Close the cookie banner if it is on screen; best-effort, the banner is page furniture.

        `count()` is 1 even for a banner that is hidden or vanishing, and reaching for such an
        element waited 30 s and failed the whole run (rvc, 2026-11-24), so a miss is ignored.
        """
        button = page.locator(COOKIE_DECLINE).first
        if not await button.is_visible():
            return
        with contextlib.suppress(PlaywrightTimeout, PlaywrightError):
            await click(page, button)
