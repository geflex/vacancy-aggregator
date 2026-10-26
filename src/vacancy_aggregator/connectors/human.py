"""Interacting with a page the way a person does (spec 003 §4).

The only direct navigation of a run is opening a search page (a bookmark); everything else is
mouse moves, clicks and wheel scrolling with human pauses.
"""

import asyncio
import contextlib
import random

from patchright.async_api import Locator, Page
from patchright.async_api import TimeoutError as PlaywrightTimeout

from vacancy_aggregator.connectors.browser import current_throttle, goto

# Upper bound of a "reading" pause on a vacancy, seconds.
READ_MAX_S = 12.0


async def open_start(page: Page, url: str, *, site: str) -> None:
    """Open a search page like a bookmark and wait until the app is interactive."""
    await goto(page, url, site=site)
    # Long-polling pages never go idle; the content is there anyway.
    with contextlib.suppress(PlaywrightTimeout):
        await page.wait_for_load_state("networkidle", timeout=15_000)
    await asyncio.sleep(random.uniform(0.8, 2.0))


async def scroll_into_view(page: Page, locator: Locator, *, max_steps: int = 40) -> None:
    """Wheel-scroll (over the element's scroll container) until the element is in the viewport."""
    viewport = page.viewport_size or await page.evaluate(
        "() => ({width: window.innerWidth, height: window.innerHeight})"
    )
    for _ in range(max_steps):
        box = await locator.bounding_box()
        if box is None:
            await locator.scroll_into_view_if_needed()
            return
        top, bottom = box["y"], box["y"] + box["height"]
        if top >= 80 and bottom <= viewport["height"] - 40:
            return
        # Wheel over the element itself: inner scroll containers (lists) scroll, not the page.
        x = box["x"] + box["width"] / 2
        y = min(max(box["y"] + box["height"] / 2, 100), viewport["height"] - 100)
        await page.mouse.move(x, y, steps=random.randint(3, 8))
        delta = (top - viewport["height"] / 3) if top < 80 else (bottom - viewport["height"] * 0.7)
        await page.mouse.wheel(0, max(min(delta, 900), -900) + random.uniform(-40, 40))
        await asyncio.sleep(random.uniform(0.15, 0.45))
    await locator.scroll_into_view_if_needed()


async def click(page: Page, locator: Locator) -> None:
    """Scroll to the element, move the mouse to a random point of it, pause, click."""
    await scroll_into_view(page, locator)
    box = await locator.bounding_box()
    if box is None:
        await locator.click()
        return
    x = box["x"] + box["width"] * random.uniform(0.3, 0.7)
    y = box["y"] + box["height"] * random.uniform(0.35, 0.65)
    await page.mouse.move(x, y, steps=random.randint(10, 25))
    await asyncio.sleep(random.uniform(0.12, 0.45))
    await page.mouse.click(x, y)


async def read_pause(text_length: int) -> None:
    """Pause as if reading a vacancy: longer texts take longer, slowed down like other pauses."""
    seconds = min(2.0 + text_length / 1500, READ_MAX_S) * random.uniform(0.6, 1.2)
    await asyncio.sleep(seconds * current_throttle().factor)
