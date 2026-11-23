"""Run results to Telegram via Bot API (spec 001 §6.1, spec 039)."""

import asyncio
import logging
from collections.abc import Sequence

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings
from vacancy_aggregator.config.models import NotificationSettings
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.notification_context import build_run_context
from vacancy_aggregator.notify.template import MAX_LENGTH, is_empty, render, split_message
from vacancy_aggregator.runs.pipeline import RunResult

log = logging.getLogger(__name__)

__all__ = [
    "MAX_LENGTH",
    "notify_results",
    "notify_text",
    "send_message",
    "should_notify",
    "split_message",
]

_MANUAL_TRIGGERS = {"manual", "cli"}


def should_notify(results: Sequence[RunResult], cfg: NotificationSettings) -> bool:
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


async def notify_results(
    results: Sequence[RunResult],
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
) -> bool:
    """Send the batch message if the settings ask for it. Never raises (spec 001 §6.1)."""
    cfg = settings.notifications
    if not should_notify(results, cfg):
        return False
    if env.telegram_bot_token is None or cfg.chat_id is None:
        log.warning("notifications enabled but TELEGRAM_BOT_TOKEN or chat_id is missing")
        return False
    try:
        maker = sessionmaker or get_sessionmaker()
        async with maker() as session:
            context = await build_run_context(session, settings, list(results))
        text = render(cfg.template, context)
    except Exception:
        # A broken template is logged; the run is not affected (spec 039 §3.2).
        log.exception("failed to render the run notification")
        return False
    if is_empty(text):
        return False
    try:
        token = env.telegram_bot_token.get_secret_value()
        for part in split_message(text):
            await send_message(token, cfg.chat_id, part)
    except Exception:
        log.exception("failed to send run notification")
        return False
    return True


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
