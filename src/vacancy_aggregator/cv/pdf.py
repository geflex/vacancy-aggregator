"""HTML → PDF in a headless Chromium (spec 009 §6; plan §4).

One browser per process, launched on first use and closed after a while without work; renders
go one at a time. Google Chrome first (that is what the docker image installs for patchright),
the bundled Chromium as a fallback.
"""

import asyncio
import contextlib
import logging
import re
import zlib

from patchright.async_api import Browser, Playwright, async_playwright
from patchright.async_api import Error as PlaywrightError

log = logging.getLogger(__name__)

IDLE_S = 300.0
_PAGE = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")


_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)


def page_count(pdf: bytes) -> int:
    """Page objects; XeLaTeX keeps them in compressed object streams, so those are looked into."""
    count = len(_PAGE.findall(pdf))
    for match in _STREAM.finditer(pdf):
        try:
            count += len(_PAGE.findall(zlib.decompress(match.group(1))))
        except zlib.error:
            continue
    return count


class PdfRenderer:
    def __init__(self, idle_s: float = IDLE_S) -> None:
        self.idle_s = idle_s
        self._lock = asyncio.Lock()
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._idle: asyncio.TimerHandle | None = None

    async def _launch(self) -> Browser:
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        if self._pw is None:
            self._pw = await async_playwright().start()
        try:
            self._browser = await self._pw.chromium.launch(channel="chrome", headless=True)
        except PlaywrightError:
            log.info("Google Chrome is unavailable for PDF, using the bundled Chromium")
            self._browser = await self._pw.chromium.launch(headless=True)
        return self._browser

    async def render(self, html: str) -> bytes:
        async with self._lock:
            if self._idle is not None:
                self._idle.cancel()
            browser = await self._launch()
            page = await browser.new_page()
            try:
                await page.set_content(html, wait_until="load")
                await page.emulate_media(media="print")
                pdf = await page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
            finally:
                await page.close()
            loop = asyncio.get_running_loop()
            self._idle = loop.call_later(self.idle_s, lambda: loop.create_task(self.close()))
            return pdf

    async def close(self) -> None:
        async with self._lock:
            if self._browser is not None:
                with contextlib.suppress(PlaywrightError):
                    await self._browser.close()
                self._browser = None
            if self._pw is not None:
                await self._pw.stop()
                self._pw = None


_renderer: PdfRenderer | None = None


def get_renderer() -> PdfRenderer:
    global _renderer
    if _renderer is None:
        _renderer = PdfRenderer()
    return _renderer
