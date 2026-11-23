"""Interacting with a page the way a person does (spec 003 §4).

The only direct navigation of a run is opening a search page (a bookmark); everything else is
mouse moves, clicks and wheel scrolling with human pauses.
"""

import asyncio
import contextlib
import random
from collections.abc import AsyncIterator

from patchright.async_api import Locator, Page, Response
from patchright.async_api import TimeoutError as PlaywrightTimeout

from vacancy_aggregator.connectors.browser import check_not_blocked, current_throttle, goto

# Upper bound of a "reading" pause on a vacancy, seconds.
READ_MAX_S = 12.0


async def open_start(page: Page, url: str, *, site: str) -> Response | None:
    """Open a search page like a bookmark and wait until the app is interactive."""
    response = await goto(page, url, site=site)
    # Long-polling pages never go idle; the content is there anyway.
    with contextlib.suppress(PlaywrightTimeout):
        await page.wait_for_load_state("networkidle", timeout=15_000)
    await asyncio.sleep(random.uniform(0.8, 2.0))
    # A shield/proxy may show its page after the navigation response (spec 036 §5.3).
    await check_not_blocked(page, site)
    return response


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


async def click(page: Page, locator: Locator, *, modifier: str | None = None) -> None:
    """Scroll to the element, move the mouse to a random point of it, pause, click.

    `modifier` is a key held during the click, e.g. "ControlOrMeta" to open a link in a new tab.
    """
    await scroll_into_view(page, locator)
    box = await locator.bounding_box()
    if box is None:
        await locator.click(modifiers=[modifier] if modifier else None)  # type: ignore[list-item]
        return
    x = box["x"] + box["width"] * random.uniform(0.3, 0.7)
    y = box["y"] + box["height"] * random.uniform(0.35, 0.65)
    await page.mouse.move(x, y, steps=random.randint(10, 25))
    await asyncio.sleep(random.uniform(0.12, 0.45))
    if modifier is None:
        await page.mouse.click(x, y)
        return
    await page.keyboard.down(modifier)
    try:
        await asyncio.sleep(random.uniform(0.05, 0.15))
        await page.mouse.click(x, y)
    finally:
        await page.keyboard.up(modifier)


@contextlib.asynccontextmanager
async def vacancy_tab(page: Page, link: Locator, *, ctrl: bool = True) -> AsyncIterator[Page]:
    """Open a vacancy in a new tab, yield the tab, then close it and return to the list (003 §4).

    `ctrl`: Ctrl+click the link, like a person opening vacancies in tabs; False when the site
    opens the new tab itself. Raises PlaywrightTimeout if no tab opened.
    """
    async with page.context.expect_page(timeout=20_000) as new_tab:
        await click(page, link, modifier="ControlOrMeta" if ctrl else None)
    tab = await new_tab.value
    try:
        await tab.bring_to_front()
        yield tab
    finally:
        await tab.close()
        await page.bring_to_front()


async def read_pause(text_length: int) -> None:
    """Pause as if reading a vacancy: longer texts take longer, slowed down like other pauses."""
    seconds = min(2.0 + text_length / 1500, READ_MAX_S) * random.uniform(0.6, 1.2)
    await asyncio.sleep(seconds * current_throttle().factor)
