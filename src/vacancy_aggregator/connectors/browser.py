"""Shared browser runtime for web platforms (plan §4.3, spec 003 §3-§4).

Every run opens Google Chrome (patchright: Playwright without automation leaks) on the
platform's persistent profile `VA_DATA_DIR/browser/<platform>/`, so the site sees the same
visitor from run to run; one run at a time per profile. Chrome is not headless: it runs on a
private virtual display (Xvfb) and falls back to headless only when Xvfb is missing. One tab per
run. Helpers: polite pauses, recognising blocks, page snapshots for fixtures.
Volumes are small, so we prefer being slow and unremarkable to being fast.
"""

import asyncio
import fcntl
import json
import logging
import os
import random
import re
import shutil
import subprocess
import time
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from patchright.async_api import (
    BrowserContext,
    Frame,
    Page,
    Playwright,
    Response,
    Route,
    async_playwright,
)
from patchright.async_api import Error as PlaywrightError
from patchright.async_api import TimeoutError as PlaywrightTimeout

from vacancy_aggregator.connectors.base import (
    ConnectorError,
    GoneError,
    RunContext,
    UnavailableError,
)

log = logging.getLogger(__name__)

CHANNEL = "chrome"  # the real Google Chrome; the bundled Chromium is a fallback
WINDOW = (1440, 900)  # stable between runs, like one person's laptop
_CAPTCHA_RE = re.compile(
    r"captcha|recaptcha|hcaptcha|cf-chl|challenge-platform|подтвердите,?\s+что\s+вы\s+не\s+робот|"
    r"are\s+you\s+a\s+robot|verify\s+you\s+are\s+human",
    re.I,
)
# A page served instead of the site: a shield challenge or a provider's block page (spec 036 §5.3).
_STUB_TITLE_RE = re.compile(
    r"just\s+a\s+moment|attention\s+required|checking\s+your\s+browser|access\s+denied|"
    r"403\s+forbidden|too\s+many\s+requests|forbidden|доступ\s+(?:ограничен|закрыт)|"
    r"сайт\s+заблокирован|ресурс\s+заблокирован|информационному\s+ресурсу\s+ограничен",
    re.I,
)
_STUB_BODY_RE = re.compile(
    r"checking\s+your\s+browser|enable\s+javascript\s+and\s+cookies|ddos\s+protection|"
    r"доступ\s+к\s+информационному\s+ресурсу\s+ограничен",
    re.I,
)


class BlockedError(ConnectorError):
    """The site refused us: geo-block, ban or captcha."""


# --- crawl pace (spec §6.0) ---------------------------------------------------------------------

MAX_OVERLOADS = 3
_OVERLOAD_STATUSES = (429, 503)


@dataclass
class Throttle:
    """Pause between page loads for one run; doubles on 429/503, aborts on repeated overload."""

    low: float = 1.5
    high: float = 4.0
    factor: float = 1.0
    overloads: int = 0

    def delay(self) -> float:
        return random.uniform(self.low, self.high) * self.factor

    def overloaded(self, site: str, status: int, retry_after: float | None) -> float:
        """Register an overload signal; return how long to wait before retrying."""
        self.overloads += 1
        if self.overloads >= MAX_OVERLOADS:
            raise ConnectorError(
                f"{site}: площадка ограничивает запросы (HTTP {status} {self.overloads} раза), "
                "прогон прерван — увеличьте request_delay"
            )
        self.factor *= 2
        return max(retry_after or 0.0, self.delay())


# Set by browser_context for the duration of a run, so connectors just call pause().
_throttle: ContextVar[Throttle | None] = ContextVar("throttle", default=None)


def current_throttle() -> Throttle:
    return _throttle.get() or Throttle()


def _retry_after(response: Response) -> float | None:
    value = (response.headers.get("retry-after") or "").strip()
    return min(float(value), 300.0) if value.isdigit() else None


# `block_resources` blocks analytics only: a page without images and fonts looks like a bot
# (spec 003 §4).
_TRACKER_RE = re.compile(
    r"google-analytics|googletagmanager|doubleclick|googlesyndication|mc\.yandex|metrika|"
    r"facebook\.(?:net|com)/(?:tr|signals)|connect\.facebook|hotjar|clarity\.ms|sentry|amplitude|"
    r"mixpanel|segment\.(?:io|com)|top-fwz1\.mail\.ru|vk\.com/rtrg|analytics\.tiktok|criteo",
    re.I,
)


def should_block(url: str) -> bool:
    return bool(_TRACKER_RE.search(url))


async def _route(route: Route) -> None:
    if should_block(route.request.url):
        await route.abort()
    else:
        await route.continue_()


class _VirtualDisplay:
    """A private Xvfb display: Chrome runs headed without a window on anyone's desktop."""

    def __init__(self) -> None:
        self.process: subprocess.Popen[bytes] | None = None
        self.name: str | None = None

    def start(self) -> str | None:
        if self.process is not None and self.process.poll() is None:
            return self.name
        if shutil.which("Xvfb") is None:
            return None
        for number in range(99, 140):
            if Path(f"/tmp/.X11-unix/X{number}").exists() or Path(f"/tmp/.X{number}-lock").exists():
                continue
            width, height = 1920, 1080
            process = subprocess.Popen(
                ["Xvfb", f":{number}", "-screen", "0", f"{width}x{height}x24", "-nolisten", "tcp"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            for _ in range(50):  # wait for the socket
                if Path(f"/tmp/.X11-unix/X{number}").exists():
                    self.process, self.name = process, f":{number}"
                    log.info("virtual display %s started", self.name)
                    return self.name
                if process.poll() is not None:
                    break
                time.sleep(0.1)
            process.kill()
        return None

    def stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            with suppress(subprocess.TimeoutExpired):
                self.process.wait(5)
            self.process = self.name = None


class _Runtime:
    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._display = _VirtualDisplay()
        self._lock = asyncio.Lock()
        self._warned_headless = False

    async def playwright(self) -> Playwright:
        async with self._lock:
            if self._playwright is None:
                self._playwright = await async_playwright().start()
            return self._playwright

    async def display(self, headed: bool) -> str | None:
        """DISPLAY for Chrome: the real one with `--headed` (debugging, passing a captcha by
        hand), else a private Xvfb; None means headless (no Xvfb installed)."""
        if headed:
            return os.environ.get("DISPLAY")
        async with self._lock:
            name = await asyncio.to_thread(self._display.start)
        if name is None and not self._warned_headless:
            self._warned_headless = True
            log.warning("Xvfb not found: Chrome runs headless, which sites detect more easily")
        return name

    async def shutdown(self) -> None:
        async with self._lock:
            if self._playwright is not None:
                await _bounded(self._playwright.stop(), "playwright.stop")
                self._playwright = None
            self._display.stop()


runtime = _Runtime()

# Closing a browser must not hold a run: a hung `close()` keeps the advisory lock of the run
# while nothing is collected, and the stall guard may not be able to cancel it (spec 040 §6.4).
CLOSE_TIMEOUT_S = 10


async def _bounded(awaitable: Awaitable[Any], what: str) -> bool:
    """Wait for `awaitable` at most `CLOSE_TIMEOUT_S`; True when it finished in time."""
    try:
        await asyncio.wait_for(awaitable, CLOSE_TIMEOUT_S)
        return True
    except TimeoutError:
        log.warning("%s did not finish in %ss, leaving it behind", what, CLOSE_TIMEOUT_S)
        return False
    except PlaywrightError as exc:  # already closed, or the browser is gone
        log.debug("%s failed: %s", what, exc)
        return False


@asynccontextmanager
async def _profile_lock(profile: Path, ctx: RunContext) -> AsyncIterator[None]:
    """One run per platform profile at a time, across processes (worker, CLI)."""
    profile.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - instant, local
    with (profile.parent / f".{profile.name}.lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            ctx.log.info("browser profile %s is busy, waiting", profile.name)
            await asyncio.to_thread(fcntl.flock, f, fcntl.LOCK_EX)
        _clear_singleton(profile)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


_SINGLETON_FILES = ("SingletonLock", "SingletonCookie", "SingletonSocket")


def _clear_singleton(profile: Path) -> None:
    """Drop Chrome's profile lock left by a crashed run or a killed container.

    Called under `_profile_lock`, so no Chrome of ours holds the profile: whatever lock is
    there is stale. Chrome refuses such a profile when the lock names another host, which is
    what a recreated container looks like. The files are symlinks, often dangling.
    """
    for name in _SINGLETON_FILES:
        (profile / name).unlink(missing_ok=True)


async def _launch(
    pw: Playwright, profile: Path, display: str | None, headed: bool, proxy: str | None
) -> BrowserContext:
    options: dict[str, Any] = {
        "headless": display is None and not headed,
        "no_viewport": True,  # the window size is the viewport, as in a real browser
        # Software WebGL: a virtual display has no GPU, and no WebGL at all stands out more.
        "args": [
            f"--window-size={WINDOW[0]},{WINDOW[1]}",
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            # `locale` reaches the first page only: a tab opened by a click sends Chrome's own
            # Accept-Language (en-US), and talanto then serves the vacancy in English.
            "--lang=ru-RU",
            "--accept-lang=ru-RU,ru",
        ],
        "locale": "ru-RU",
        "timezone_id": "Europe/Moscow",
        "proxy": {"server": proxy} if proxy else None,
    }
    if display:
        options["env"] = {**os.environ, "DISPLAY": display}
    try:
        return await pw.chromium.launch_persistent_context(str(profile), channel=CHANNEL, **options)
    except PlaywrightError as exc:
        if "chrome" not in str(exc).lower() or "executable" not in str(exc).lower():
            raise ConnectorError(f"не удалось запустить браузер: {exc}") from exc
        log.warning(
            "Google Chrome not found, using the bundled Chromium (`patchright install chrome`)"
        )
    try:
        return await pw.chromium.launch_persistent_context(str(profile), **options)
    except PlaywrightError as exc:
        raise ConnectorError(
            f"не удалось запустить браузер: {exc}. Выполните `uv run patchright install chrome`"
        ) from exc


@asynccontextmanager
async def browser_context(ctx: RunContext, *, proxy: str | None = None) -> AsyncIterator[Page]:
    """The run's only tab, in Chrome on the platform's persistent profile (spec 003 §3)."""
    profile = ctx.env.data_dir / "browser" / ctx.source.platform
    async with _profile_lock(profile, ctx):
        pw = await runtime.playwright()
        display = await runtime.display(ctx.options.headed)
        context = await _launch(pw, profile, display, ctx.options.headed, proxy)
        context.set_default_timeout(30_000)
        if ctx.block_resources:
            await context.route("**/*", _route)
        if ctx.options.trace:
            await context.tracing.start(screenshots=True, snapshots=True)
        page = context.pages[0] if context.pages else await context.new_page()
        for extra in context.pages[1:]:  # tabs restored from the previous session
            await extra.close()

        def log_navigation(frame: Frame) -> None:
            if frame == page.main_frame:
                ctx.log.debug("page: %s", frame.url)

        page.on("framenavigated", log_navigation)
        status = None

        def navigation_response(response: Response) -> None:
            nonlocal status
            if response.request.is_navigation_request() and response.frame == page.main_frame:
                status = response.status

        if ctx.options.failure:
            page.on("response", navigation_response)
        token = _throttle.set(Throttle(*ctx.request_delay))
        try:
            yield page
        except (GoneError, UnavailableError):
            raise
        except Exception as exc:
            if ctx.options.failure:
                await ctx.options.failure.capture(exc, page=page, status=status)
            raise
        finally:
            _throttle.reset(token)
            if ctx.options.trace:
                stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
                path = ctx.env.data_dir / "traces" / f"{ctx.source.id}-{stamp}.zip"
                path.parent.mkdir(parents=True, exist_ok=True)
                if await _bounded(context.tracing.stop(path=str(path)), "tracing.stop"):
                    ctx.log.info("trace saved to %s", path)
            await _bounded(context.close(), "context.close")


async def pause() -> None:
    """Polite pause between page loads: the run's request_delay, slowed down after overloads."""
    await asyncio.sleep(current_throttle().delay())


async def goto(page: Page, url: str, *, retries: int = 3, site: str = "") -> Response | None:
    """Navigate with retries; raise BlockedError on 403/451/captcha, slow down on 429/503."""
    throttle = current_throttle()
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            response = await page.goto(url, wait_until="domcontentloaded")
        except PlaywrightTimeout as exc:
            last_exc = exc
        except PlaywrightError as exc:
            last_exc = exc
            if "ERR_NAME_NOT_RESOLVED" in str(exc) or "ERR_CONNECTION_REFUSED" in str(exc):
                break
        else:
            status = response.status if response else 0
            if status in (403, 451):
                # A captcha/anti-bot page is a real block. Any other page means the site is up and
                # only this resource is closed to us — a vacancy hidden from search (029 §4.4).
                await check_not_blocked(page, site)
                if status == 403 and await _served_own_page(page):
                    raise UnavailableError(
                        f"{url}: HTTP {status} — страница недоступна{_hint(site)}"
                    )
                raise BlockedError(f"{url}: HTTP {status} — доступ закрыт{_hint(site)}")
            if response is not None and status in _OVERLOAD_STATUSES:
                await asyncio.sleep(
                    throttle.overloaded(site or url, status, _retry_after(response))
                )
                last_exc = ConnectorError(f"{url}: HTTP {status}")
                continue
            if status >= 500:
                last_exc = ConnectorError(f"{url}: HTTP {status}")
            else:
                await check_not_blocked(page, site)
                return response
        await asyncio.sleep(2**attempt * 3)
    raise ConnectorError(f"{url}: не удалось открыть страницу: {last_exc}")


def _hint(site: str) -> str:
    return ", проверьте VPN/прокси для hh.ru" if site == "hh" else ""


async def check_not_blocked(page: Page, site: str = "") -> None:
    title = (await page.title()) or ""
    body = await page.evaluate("() => document.body ? document.body.innerText.slice(0, 3000) : ''")
    if (
        _CAPTCHA_RE.search(title)
        or _CAPTCHA_RE.search(body)
        or _STUB_TITLE_RE.search(title)
        or _STUB_BODY_RE.search(body)
    ):
        raise BlockedError(
            f"{site or page.url}: сайт показывает капчу/антибот-проверку или заглушку{_hint(site)}"
        )


async def _served_own_page(page: Page) -> bool:
    """True if the response carried the site's own page, not an empty/blocked stub.

    A `403` with real content and no captcha is the site refusing one resource (a hidden hh
    vacancy), not a site-wide block (spec 029 §4.4).
    """
    title = ((await page.title()) or "").strip()
    body = await page.evaluate("() => document.body ? document.body.innerText.trim() : ''")
    return bool(title or body)


_SCRIPT_RE = re.compile(
    r"<script(?![^>]*application/ld\+json)[^>]*>.*?</script>|<style[^>]*>.*?</style>|<svg.*?</svg>"
    r"|<template[^>]*>.*?</template>|<noscript[^>]*>.*?</noscript>",
    re.S | re.I,
)


_STYLE_ATTR_RE = re.compile(r'\s+style="[^"]*"')


def strip_page(html: str) -> str:
    """Drop scripts (keeping JSON-LD), styles, templates and SVG icons from a page snapshot."""
    return _STYLE_ATTR_RE.sub("", _SCRIPT_RE.sub("", html))


class Recorder:
    """Saves raw pages/JSON into `--record DIR/<source>/` for test fixtures."""

    def __init__(self, ctx: RunContext) -> None:
        self.dir: Path | None = (
            ctx.options.record_dir / ctx.source.id if ctx.options.record_dir else None
        )
        self._n = 0

    def save_page(self, name: str, html: str) -> None:
        """A DOM snapshot for parser fixtures: without scripts (except JSON-LD) and styles."""
        if self.dir is not None:
            self.save(name, strip_page(html))

    def save(self, name: str, content: str | Any) -> None:
        if self.dir is None:
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        self._n += 1
        safe = re.sub(r"[^\w.-]+", "_", name)[:80]
        if isinstance(content, str):
            (self.dir / f"{self._n:03d}-{safe}").write_text(content, encoding="utf-8")
        else:
            (self.dir / f"{self._n:03d}-{safe}.json").write_text(
                json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8"
            )
