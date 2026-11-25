"""Spec 049: what the sidebar shows as background work."""

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.db.models import (
    AnalystRun,
    ChatMessage,
    ChatThread,
    CvAdaptation,
    CvVariant,
    LlmGeneration,
    Run,
    Vacancy,
)
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.tasks import active_tasks

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    """
keywords: [python]
sources:
  - {id: hh, platform: hh, name: hh.ru}
  - {id: tg, platform: telegram, url: "https://t.me/abcd_jobs"}
""",
    Path("settings.yaml"),
).settings
NOW = datetime.now(UTC)


def run(source_id: str = "hh", **kw) -> Run:
    return Run(
        source_id=source_id,
        batch_id=uuid.uuid4(),
        trigger=kw.pop("trigger", "manual"),
        status=kw.pop("status", "running"),
        **kw,
    )


async def _vacancy(session, source_id: str = "hh", external_id: str = "1") -> Vacancy:
    vacancy = Vacancy(source_id=source_id, external_id=external_id, title="Senior Python Developer")
    position_sync.new_vacancy(session, vacancy)
    await position_sync.apply(session)
    return vacancy


async def test_runs_include_refresh_and_by_link_and_exclude_finished(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        vacancy = await _vacancy(session)
        queued = run(status="queued")
        running = run("tg", status="running", fetched=10, matched=3)
        finished = run(status="success")
        refresh = run(trigger="refresh", vacancy_id=vacancy.id)
        by_link = run("tg", trigger="add_by_link", link="https://example.com/job/1")
        session.add_all([queued, running, finished, refresh, by_link])

    async with db() as session:
        found = await active_tasks(session, SETTINGS)

    runs = {task.title: task for task in found.runs}
    assert set(runs) == {"hh.ru", "tg", "Senior Python Developer", "Добавление по ссылке"}
    assert runs["hh.ru"].status == "queued"
    assert runs["tg"].status == "running"
    assert runs["tg"].detail == "получено 10 · подошло 3"
    assert runs["Senior Python Developer"].href == f"/vacancies/{vacancy.id}"
    assert runs["Добавление по ссылке"].detail == "https://example.com/job/1"
    assert all(task.kind == "run" for task in found.runs)


async def test_notifications_are_a_separate_task(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        session.add(
            run(
                status="success",
                finished_at=NOW,
                notify=True,
            )
        )

    async with db() as session:
        found = await active_tasks(session, SETTINGS)

    notifications = next((t for t in found.tasks if t.kind == "notifications"), None)
    assert notifications is not None
    assert notifications.title == "Уведомления"
    assert notifications.status == "queued"
    assert notifications.detail == "К отправке: 1"
    assert notifications.href == "/runs"
    assert not any(task.kind == "notifications" for task in found.runs)


async def test_dedup_recalculation_has_progress(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        await _vacancy(session)
        await _vacancy(session, "tg", "2")

    async with db() as session:
        found = await active_tasks(session, SETTINGS)

    dedup = next((t for t in found.tasks if t.kind == "dedup"), None)
    assert dedup is not None
    assert dedup.progress is not None
    assert dedup.progress.total == 2
    assert dedup.progress.done == 0
    assert dedup.detail == "осталось 2"
    assert dedup.status == "queued"


async def test_metadata_recalculation_is_a_task_not_a_run(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        vacancy = await _vacancy(session)
        vacancy.skills_version = "old"

    async with db() as session:
        found = await active_tasks(session, SETTINGS, metadata_version="new")

    metadata = next((t for t in found.tasks if t.kind == "metadata"), None)
    assert metadata is not None
    assert metadata.progress is not None
    assert metadata.progress.total == 1
    assert metadata.progress.done == 0
    assert metadata.status == "queued"
    assert not any(task.kind == "metadata" for task in found.runs)


async def test_running_llm_work_is_listed_and_finished_is_not(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        vacancy = await _vacancy(session)
        variant = CvVariant(name="Python")
        session.add(variant)
        await session.flush()
        thread = ChatThread(vacancy_id=vacancy.id, title="Чат по вакансии")
        session.add(thread)
        await session.flush()
        message = ChatMessage(thread_id=thread.id, role="assistant", kind="text", status="running")
        session.add_all(
            [
                LlmGeneration(
                    vacancy_id=vacancy.id,
                    provider_id="provider",
                    protocol="openai",
                    model="model",
                    lang="ru",
                    status="running",
                    resume_mode="variant",
                ),
                LlmGeneration(
                    provider_id="provider",
                    protocol="openai",
                    model="model",
                    lang="ru",
                    status="done",
                    resume_mode="variant",
                ),
                AnalystRun(
                    question="Сколько вакансий с Python?",
                    provider_id="provider",
                    model="model",
                    status="running",
                ),
                AnalystRun(
                    question="Старый вопрос",
                    provider_id="provider",
                    model="model",
                    status="done",
                ),
                message,
                ChatMessage(thread_id=thread.id, role="assistant", kind="text", status="done"),
                CvAdaptation(
                    variant_id=variant.id,
                    vacancy_id=vacancy.id,
                    lang="ru",
                    provider_id="provider",
                    protocol="openai",
                    model="model",
                    base_hash="hash",
                    status="running",
                ),
                CvAdaptation(
                    variant_id=variant.id,
                    vacancy_id=vacancy.id,
                    lang="ru",
                    provider_id="provider",
                    protocol="openai",
                    model="model",
                    base_hash="hash",
                    status="pending",
                ),
            ]
        )

    async with db() as session:
        found = await active_tasks(session, SETTINGS)

    kinds = [task.kind for task in found.tasks]
    assert kinds.count("cover_letter") == 1
    assert kinds.count("analyst") == 1
    assert kinds.count("chat") == 1
    assert kinds.count("tailor") == 1
    chat = next(task for task in found.tasks if task.kind == "chat")
    assert chat.href == f"/vacancies/{vacancy.id}/chat/{thread.id}"
    tailor = next(task for task in found.tasks if task.kind == "tailor")
    assert tailor.href == f"/cv/{variant.id}/tailor"


async def test_no_work_means_no_indicators(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)

    async with db() as session:
        found = await active_tasks(session, SETTINGS)

    assert found.runs == []
    assert found.tasks == []
