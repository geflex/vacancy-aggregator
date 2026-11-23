"""Run results to Telegram via Bot API (spec 001 §6.1, spec 039)."""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings
from vacancy_aggregator.config.models import NotificationSettings
from vacancy_aggregator.db.models import Run
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain import run_notifications
from vacancy_aggregator.domain.notification_context import build_batch_context
from vacancy_aggregator.notify.template import MAX_LENGTH, is_empty, render, split_message
from vacancy_aggregator.runs.pipeline import RunResult

log = logging.getLogger(__name__)

__all__ = [
    "MAX_LENGTH",
    "notify_batch",
    "notify_text",
    "send_message",
    "send_pending",
    "should_notify",
    "split_message",
]

_MANUAL_TRIGGERS = {"manual", "cli"}
# One delivery at a time in this process: a live message and a catch-up pass must not both send
# the same batch (spec 040 accepts at-least-once across processes, not within one).
_delivery_lock = asyncio.Lock()


def should_notify(results: Sequence[Any], cfg: NotificationSettings) -> bool:
    """Whether this batch is worth a message (spec 039 §3.2).

    `manual` is a permission, not content: without it a batch of manual/CLI runs stays silent.
    The rendered text decides the rest: an empty message is not sent.
    """
    if not cfg.enabled or not cfg.run.enabled or not results:
        return False
    return cfg.run.manual or not all(r.trigger in _MANUAL_TRIGGERS for r in results)


async def send_message(token: str, chat_id: int | str, text: str, *, retries: int = 3) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        for attempt in range(retries):
            try:
                response = await client.post(url, json=payload)
                if response.status_code == 200:
                    return
                if 400 <= response.status_code < 500 and response.status_code != 429:
                    raise RuntimeError(f"Bot API {response.status_code}: {response.text[:300]}")
            except httpx.HTTPError as exc:
                log.warning("Bot API request failed: %s", exc)
            await asyncio.sleep(2**attempt)
    raise RuntimeError("Bot API: не удалось отправить сообщение")


async def notify_batch(
    batch_id: uuid.UUID,
    settings: Settings,
    env: EnvSettings,
    *,
    busy: Sequence[RunResult] = (),
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
) -> bool:
    """Send the batch message if the settings ask for it. Never raises (spec 001 §6.1).

    The message is rendered from the saved runs and lists, so a missed live send is retried by
    `send_pending` (spec 040 §4). `busy` are the sources that did not get their own run.
    """
    maker = sessionmaker or get_sessionmaker()
    async with maker() as session:
        runs = await run_notifications.batch_runs(session, batch_id)
    return await _deliver(runs, settings, env, maker, extra=list(busy))


async def send_pending(
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
) -> int:
    """Deliver the messages missed by a crash or a Telegram error (spec 040 §4.3). Never raises."""
    maker = sessionmaker or get_sessionmaker()
    try:
        async with maker.begin() as session:
            stale = await run_notifications.mark_stale(session)
        if stale:
            log.info("notifications: %d old runs marked handled without sending", stale)
        async with maker() as session:
            batches = await run_notifications.pending_batches(session)
    except Exception:
        log.exception("failed to collect pending notifications")
        return 0
    sent = 0
    for runs in batches:
        if await _deliver(runs, settings, env, maker):
            sent += 1
    return sent


async def _deliver(
    runs: list[Run],
    settings: Settings,
    env: EnvSettings,
    maker: async_sessionmaker[AsyncSession],
    *,
    extra: list[RunResult] | None = None,
) -> bool:
    extra = extra or []
    if not runs and not extra:
        return False
    async with _delivery_lock:
        return await _deliver_locked(runs, settings, env, maker, extra)


async def _deliver_locked(
    runs: list[Run],
    settings: Settings,
    env: EnvSettings,
    maker: async_sessionmaker[AsyncSession],
    extra: list[RunResult],
) -> bool:
    cfg = settings.notifications
    if not cfg.enabled or not cfg.run.enabled or not should_notify([*runs, *extra], cfg):
        await _handled(maker, runs)
        return False
    if env.telegram_bot_token is None or cfg.chat_id is None:
        log.warning("notifications enabled but TELEGRAM_BOT_TOKEN or chat_id is missing")
        await _handled(maker, runs)
        return False
    try:
        async with maker() as session:
            context = await build_batch_context(session, settings, runs, extra=extra)
        text = render(cfg.template, context)
    except Exception:
        # A broken template is logged; the run is not affected (spec 039 §3.2).
        log.exception("failed to render the run notification")
        await _handled(maker, runs)
        return False
    if is_empty(text):
        await _handled(maker, runs)
        return False
    try:
        token = env.telegram_bot_token.get_secret_value()
        for part in split_message(text):
            await send_message(token, cfg.chat_id, part)
    except Exception:
        # The message stays pending and is retried by `send_pending` (spec 040 §4.2).
        log.exception("failed to send run notification")
        return False
    await _handled(maker, runs)
    return True


async def _handled(maker: async_sessionmaker[AsyncSession], runs: list[Run]) -> None:
    if not runs:
        return
    async with maker.begin() as session:
        await run_notifications.mark_handled(session, [run.id for run in runs])


async def notify_text(text: str, settings: Settings, env: EnvSettings) -> bool:
    """Free-form message (config errors, tests). Never raises."""
    cfg = settings.notifications
    if env.telegram_bot_token is None or cfg.chat_id is None:
        return False
    try:
        await send_message(env.telegram_bot_token.get_secret_value(), cfg.chat_id, text)
    except Exception:
        log.exception("failed to send notification")
        return False
    return True
