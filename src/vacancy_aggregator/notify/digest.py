"""The scheduled digest over the runs since the last one (spec 039 §6)."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings
from vacancy_aggregator.db.models import NotificationDigestState
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.notification_context import build_digest_context
from vacancy_aggregator.notify import telegram_bot
from vacancy_aggregator.notify.template import is_empty, render, split_message

log = logging.getLogger(__name__)

DIGEST_KEY = "digest"
FIRST_PERIOD = timedelta(hours=24)


@dataclass
class DigestResult:
    sent: bool = False
    empty: bool = False
    error: str | None = None


async def last_sent(sessionmaker: async_sessionmaker[AsyncSession]) -> datetime | None:
    """The end of the last digest period read (the scheduler counts an interval from it)."""
    async with sessionmaker() as session:
        state = await session.get(NotificationDigestState, DIGEST_KEY)
        return state.last_sent_at if state is not None else None


async def _mark_sent(sessionmaker: async_sessionmaker[AsyncSession], at: datetime) -> None:
    async with sessionmaker.begin() as session:
        state = await session.get(NotificationDigestState, DIGEST_KEY)
        if state is None:
            session.add(NotificationDigestState(key=DIGEST_KEY, last_sent_at=at))
        else:
            state.last_sent_at = at


async def run_digest(
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    *,
    manual: bool = False,
    now: datetime | None = None,
) -> DigestResult:
    """Render and send the digest for the period since the last send. Never raises.

    An empty render still moves the state (the period is read); a render or send error does not
    (spec 039 §6). `manual` is the CLI check: it works with `digest.enabled: false` too.
    """
    cfg = settings.notifications
    if not cfg.enabled or not (cfg.digest.enabled or manual):
        return DigestResult()
    if env.telegram_bot_token is None or cfg.chat_id is None:
        log.warning("digest enabled but TELEGRAM_BOT_TOKEN or chat_id is missing")
        return DigestResult(error="TELEGRAM_BOT_TOKEN или chat_id не заданы")
    maker = sessionmaker or get_sessionmaker()
    until = now or datetime.now(UTC)
    since = (await last_sent(maker)) or until - FIRST_PERIOD
    try:
        async with maker() as session:
            context = await build_digest_context(session, settings, since, until)
        text = render(cfg.template, context)
    except Exception as exc:
        log.exception("failed to render the digest")
        return DigestResult(error=str(exc))
    if is_empty(text):
        # The period is read: move it so the same runs are not read again (spec 039 §6).
        await _mark_sent(maker, until)
        return DigestResult(empty=True)
    try:
        token = env.telegram_bot_token.get_secret_value()
        for part in split_message(text):
            await telegram_bot.send_message(token, cfg.chat_id, part)
    except Exception as exc:
        log.exception("failed to send the digest")
        return DigestResult(error=str(exc))
    await _mark_sent(maker, until)
    return DigestResult(sent=True)
