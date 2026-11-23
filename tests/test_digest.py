"""Spec 039 §6: the digest period and its state."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_pipeline import FakeConnector, item

from vacancy_aggregator.config import EnvSettings, Settings, parse_config
from vacancy_aggregator.db.models import NotificationDigestState
from vacancy_aggregator.notify import digest, telegram_bot
from vacancy_aggregator.runs.pipeline import run_source

pytestmark = pytest.mark.db


def settings(digest_on: bool = True) -> Settings:
    return parse_config(
        "keywords: [python]\n"
        "notifications:\n"
        "  enabled: true\n"
        "  chat_id: 1\n"
        f"  digest: {{enabled: {str(digest_on).lower()}, schedule: '1d'}}\n"
        "sources: [{id: fake, platform: talanto}]\n",
        Path("settings.yaml"),
    ).settings


def env() -> EnvSettings:
    from pydantic import SecretStr

    return EnvSettings(telegram_bot_token=SecretStr("token"))


async def collect(db, settings_: Settings) -> None:
    await run_source(
        "fake",
        settings_,
        env=EnvSettings(),
        sessionmaker=db,
        connector_factory=lambda _: FakeConnector([item("1", "Python dev", "")]),
    )


async def state(db) -> NotificationDigestState | None:
    async with db() as session:
        return await session.get(NotificationDigestState, digest.DIGEST_KEY)


async def test_the_digest_is_sent_and_the_state_moves(db, monkeypatch) -> None:
    sent: list[str] = []

    async def fake(token, chat_id, text, **kw):
        sent.append(text)

    monkeypatch.setattr(telegram_bot, "send_message", fake)
    settings_ = settings()
    await collect(db, settings_)
    until = datetime.now(UTC) + timedelta(minutes=1)

    result = await digest.run_digest(settings_, env(), db, now=until)

    assert result.sent and not result.error
    assert sent and "Python dev" in sent[0]
    saved = await state(db)
    assert saved is not None and saved.last_sent_at == until


async def test_an_empty_period_sends_the_digest_placeholder(db, monkeypatch) -> None:
    sent: list[str] = []

    async def fake(token, chat_id, text, **kw):
        sent.append(text)

    monkeypatch.setattr(telegram_bot, "send_message", fake)
    settings_ = settings()
    until = datetime.now(UTC) + timedelta(minutes=1)

    result = await digest.run_digest(settings_, env(), db, now=until)

    assert result.sent and not result.empty
    assert sent and "Дайджест вакансий" in sent[0] and "Никаких изменений" in sent[0]
    saved = await state(db)
    assert saved is not None and saved.last_sent_at == until


async def test_a_send_error_does_not_move_the_state(db, monkeypatch) -> None:
    async def broken(*args, **kw):
        raise RuntimeError("telegram is down")

    monkeypatch.setattr(telegram_bot, "send_message", broken)
    settings_ = settings()
    await collect(db, settings_)

    result = await digest.run_digest(
        settings_, env(), db, now=datetime.now(UTC) + timedelta(hours=1)
    )

    assert result.error and "telegram is down" in result.error
    assert await state(db) is None


async def test_the_disabled_digest_does_nothing(db, monkeypatch) -> None:
    async def fake(*args, **kw):
        raise AssertionError("must not send")

    monkeypatch.setattr(telegram_bot, "send_message", fake)
    settings_ = settings(digest_on=False)
    await collect(db, settings_)

    result = await digest.run_digest(settings_, env(), db)

    assert not result.sent and not result.empty
    assert await state(db) is None


async def test_manual_run_works_with_the_digest_off(db, monkeypatch) -> None:
    sent: list[str] = []

    async def fake(token, chat_id, text, **kw):
        sent.append(text)

    monkeypatch.setattr(telegram_bot, "send_message", fake)
    settings_ = settings(digest_on=False)
    await collect(db, settings_)

    result = await digest.run_digest(settings_, env(), db, manual=True)

    assert result.sent and sent
