"""Closing a browser is bounded (spec 040 §6.4)."""

import asyncio
import logging

from vacancy_aggregator.connectors import browser


async def test_a_finished_close_passes(monkeypatch) -> None:
    monkeypatch.setattr(browser, "CLOSE_TIMEOUT_S", 0.5)
    closed = []

    async def close() -> None:
        closed.append(True)

    assert await browser._bounded(close(), "context.close") is True
    assert closed == [True]


async def test_a_hung_close_is_left_behind(monkeypatch, caplog) -> None:
    monkeypatch.setattr(browser, "CLOSE_TIMEOUT_S", 0.05)

    async def close() -> None:
        await asyncio.Event().wait()

    with caplog.at_level(logging.WARNING, logger="vacancy_aggregator.connectors.browser"):
        finished = await browser._bounded(close(), "context.close")

    assert finished is False
    assert "context.close did not finish in 0.05s" in caplog.text
