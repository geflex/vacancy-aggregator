"""Crawl pace helpers (spec §6.0) without a browser."""

import pytest

from vacancy_aggregator.connectors import browser
from vacancy_aggregator.connectors.base import ConnectorError
from vacancy_aggregator.connectors.browser import MAX_OVERLOADS, Throttle, should_block


def test_delay_within_range() -> None:
    throttle = Throttle(2.0, 3.0)
    assert all(2.0 <= throttle.delay() <= 3.0 for _ in range(50))


def test_overload_doubles_delay_then_aborts() -> None:
    throttle = Throttle(1.0, 1.0)
    assert throttle.overloaded("hh", 429, None) == 2.0
    assert throttle.overloaded("hh", 503, 60) == 60  # Retry-After wins when longer
    assert throttle.delay() == 4.0  # stays slowed down for the rest of the run
    with pytest.raises(ConnectorError, match="ограничивает запросы"):
        for _ in range(MAX_OVERLOADS):
            throttle.overloaded("hh", 429, None)


async def test_pause_uses_the_run_throttle(monkeypatch) -> None:
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(browser.asyncio, "sleep", fake_sleep)
    token = browser._throttle.set(Throttle(7.0, 7.0))
    try:
        await browser.pause()
    finally:
        browser._throttle.reset(token)
    await browser.pause()  # outside a run: defaults
    assert slept[0] == 7.0 and 1.5 <= slept[1] <= 4.0


@pytest.mark.parametrize(
    ("resource_type", "url", "blocked"),
    [
        ("image", "https://hh.ru/logo.png", True),
        ("font", "https://fonts.example/x.woff2", True),
        ("media", "https://x/video.mp4", True),
        ("script", "https://mc.yandex.ru/metrika/tag.js", True),
        ("script", "https://www.googletagmanager.com/gtm.js", True),
        ("xhr", "https://talanto.work/api/jobs/?q=python", False),
        ("document", "https://hh.ru/vacancy/1", False),
        ("script", "https://hh.ru/static/app.js", False),
        ("stylesheet", "https://hirify.me/_nuxt/app.css", False),
    ],
)
def test_should_block(resource_type: str, url: str, blocked: bool) -> None:
    assert should_block(resource_type, url) is blocked
