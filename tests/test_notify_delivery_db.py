"""Spec 040 §4: messages are rendered from the database and delivered at least once."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from test_pipeline import FakeConnector, item

from vacancy_aggregator.config import EnvSettings, Settings, parse_config
from vacancy_aggregator.db.models import Run
from vacancy_aggregator.domain.notification_context import build_batch_context
from vacancy_aggregator.notify import telegram_bot
from vacancy_aggregator.runs.pipeline import RunResult, run_source

pytestmark = pytest.mark.db

TEMPLATE = (
    "{% for r in runs %}[{{ r.status }}]{% endfor %} "
    "{% for s in new_sets %}{% for v in s.items %}{{ v.title }} | {% endfor %}{% endfor %}"
)


def settings_for(*, enabled: bool = True, template: str = TEMPLATE) -> Settings:
    return parse_config(
        "keywords: [python]\n"
        "notifications:\n"
        f"  enabled: {'true' if enabled else 'false'}\n"
        "  chat_id: 1\n"
        f"  template: {json.dumps(template)}\n"
        "sources: [{id: fake, platform: talanto}]\n",
        Path("settings.yaml"),
    ).settings


ENV = EnvSettings(telegram_bot_token="123:abc")


@pytest.fixture
def sent(monkeypatch) -> list[str]:
    texts: list[str] = []

    async def fake_send(token, chat_id, text, **kw):
        texts.append(text)

    monkeypatch.setattr(telegram_bot, "send_message", fake_send)
    return texts


async def make_run(db, settings: Settings, *items) -> Run:
    await run_source(
        "fake",
        settings,
        env=EnvSettings(),
        sessionmaker=db,
        connector_factory=lambda _: FakeConnector(list(items)),
    )
    async with db() as session:
        run = await session.scalar(select(Run))
        assert run is not None
        return run


async def test_the_message_is_rendered_from_the_database_and_marked(db, sent) -> None:
    settings = settings_for()
    run = await make_run(db, settings, item("1", "Python dev"), item("2", "Python lead"))
    assert await telegram_bot.notify_batch(run.batch_id, settings, ENV, sessionmaker=db)
    assert len(sent) == 1 and "[success]" in sent[0]
    assert "Python dev" in sent[0] and "Python lead" in sent[0]

    async with db() as session:
        saved = await session.get_one(Run, run.id)
        assert saved.notified_at is not None
        # A second pass must not repeat the message.
    assert not await telegram_bot.notify_batch(run.batch_id, settings, ENV, sessionmaker=db)
    assert len(sent) == 1


async def test_the_catch_up_waits_for_the_whole_batch(db, sent) -> None:
    settings = settings_for()
    run = await make_run(db, settings, item("1", "Python dev"))
    async with db.begin() as session:
        session.add(
            Run(
                source_id="fake",
                batch_id=run.batch_id,
                trigger="schedule",
                status="running",
            )
        )
    assert await telegram_bot.send_pending(settings, ENV, db) == 0
    async with db() as session:
        assert (await session.get_one(Run, run.id)).notified_at is None

    async with db.begin() as session:
        sibling = await session.scalar(select(Run).where(Run.status == "running"))
        sibling.status, sibling.finished_at = "success", datetime.now(UTC)
    assert await telegram_bot.send_pending(settings, ENV, db) == 1
    assert len(sent) == 1 and "Python dev" in sent[0]
    async with db() as session:
        assert (await session.get_one(Run, run.id)).notified_at is not None


async def test_a_telegram_error_keeps_the_message_pending(db, monkeypatch) -> None:
    settings = settings_for()
    run = await make_run(db, settings, item("1", "Python dev"))
    calls = []

    async def broken(*a, **kw):
        calls.append(a)
        raise RuntimeError("Bot API 500")

    monkeypatch.setattr(telegram_bot, "send_message", broken)
    assert not await telegram_bot.notify_batch(run.batch_id, settings, ENV, sessionmaker=db)
    async with db() as session:
        assert (await session.get_one(Run, run.id)).notified_at is None

    texts = []

    async def working(token, chat_id, text, **kw):
        texts.append(text)

    monkeypatch.setattr(telegram_bot, "send_message", working)
    assert await telegram_bot.send_pending(settings, ENV, db) == 1
    assert texts and "Python dev" in texts[0]


async def test_switched_off_notifications_are_marked_without_sending(db, sent) -> None:
    settings = settings_for(enabled=False)
    run = await make_run(db, settings, item("1", "Python dev"))
    assert not await telegram_bot.notify_batch(run.batch_id, settings, ENV, sessionmaker=db)
    assert sent == []
    async with db() as session:
        assert (await session.get_one(Run, run.id)).notified_at is not None


async def test_an_old_run_is_marked_without_sending(db, sent) -> None:
    settings = settings_for()
    run = await make_run(db, settings, item("1", "Python dev"))
    async with db.begin() as session:
        saved = await session.get_one(Run, run.id)
        saved.finished_at = datetime.now(UTC) - timedelta(hours=25)
    assert await telegram_bot.send_pending(settings, ENV, db) == 0
    assert sent == []
    async with db() as session:
        assert (await session.get_one(Run, run.id)).notified_at is not None


async def test_an_interrupted_run_shows_its_partial_lists(db, sent) -> None:
    settings = settings_for()
    run = await make_run(db, settings, item("1", "Python dev"))
    async with db.begin() as session:
        saved = await session.get_one(Run, run.id)
        saved.status = "failed"
        saved.interrupted_at = datetime.now(UTC)
        saved.error = "прервано: процесс сборщика был перезапущен"
    assert await telegram_bot.notify_batch(run.batch_id, settings, ENV, sessionmaker=db)
    assert "[failed]" in sent[0] and "Python dev" in sent[0]


async def test_the_run_info_and_busy_lines_come_from_the_batch(db) -> None:
    settings = settings_for()
    run = await make_run(db, settings, item("1", "Python dev"))
    async with db.begin() as session:
        saved = await session.get_one(Run, run.id)
        saved.created = 42  # the counters are read from the row, not from memory
    async with db() as session:
        batch = await session.get_one(Run, run.id)
        busy = RunResult(
            run_id=0,
            source_id="other",
            source_name="OTHER",
            trigger="manual",
            status="busy",
            error="уже выполняется",
        )
        context = await build_batch_context(session, settings, [batch], extra=[busy])
    assert context.runs[0].created == 42
    assert [r.status for r in context.warnings] == ["busy"]


async def test_a_message_with_only_busy_sources_still_goes(db, sent) -> None:
    settings = settings_for()
    busy = [
        RunResult(
            run_id=0,
            source_id="fake",
            source_name="FAKE",
            trigger="manual",
            status="busy",
            error="уже выполняется",
        )
    ]
    assert await telegram_bot.notify_batch(uuid.uuid4(), settings, ENV, busy=busy, sessionmaker=db)
    assert len(sent) == 1 and "[busy]" in sent[0]
