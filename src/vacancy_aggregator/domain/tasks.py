"""What the sidebar shows as running in the background (spec 049).

Runs are their own group: a source run, a one-vacancy refresh or adding a vacancy by a link.
Everything else is a task: the notification outbox, the duplicate recomputation and the running
LLM streams. The state comes from the database: the worker is a separate process and there may be
several browser tabs.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config import Settings
from vacancy_aggregator.db.models import (
    AnalystRun,
    ChatMessage,
    ChatThread,
    CvAdaptation,
    FeedReviewRun,
    LlmGeneration,
    Run,
    Source,
    Vacancy,
)
from vacancy_aggregator.domain import run_notifications, vacancy_views

# The sidebar is a hint, not a log: more rows than this never fit into a tooltip.
LIMIT = 20
# Analyst runs left `running` by a dead process are shown as stopped after this (spec 025 §8).
ANALYST_STALE_AFTER = timedelta(minutes=10)
# A long question or URL is cut for the tooltip; the page shows it in full.
DETAIL_CHARS = 120


@dataclass(frozen=True)
class TaskProgress:
    done: int
    total: int | None = None


@dataclass(frozen=True)
class ActiveTask:
    kind: str  # run | notifications | dedup | cover_letter | analyst | chat | tailor
    title: str
    status: str  # running | queued
    detail: str | None = None
    progress: TaskProgress | None = None
    href: str | None = None


@dataclass(frozen=True)
class ActiveTasks:
    runs: list[ActiveTask]
    tasks: list[ActiveTask]


def _clip(text: str | None, limit: int = DETAIL_CHARS) -> str | None:
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _run_task(run: Run, source_name: str, vacancy_title: str | None) -> ActiveTask:
    if run.vacancy_id is not None:
        title = vacancy_title or "Обновление вакансии"
        detail: str | None = (
            f"Обновление вакансии «{title}»" if vacancy_title else "Обновление вакансии"
        )
        href = f"/vacancies/{run.vacancy_id}"
    elif run.link is not None:
        title = "Добавление по ссылке"
        detail = _clip(run.link)
        href = "/runs"
    else:
        title = source_name
        detail = (
            f"получено {run.fetched} · подошло {run.matched}" if run.status == "running" else None
        )
        href = f"/runs?source_id={quote(run.source_id, safe='')}"
    return ActiveTask(
        kind="run",
        title=title,
        status=run.status,
        detail=detail,
        href=href,
    )


async def _runs(session: AsyncSession) -> list[ActiveTask]:
    rows = (
        await session.execute(
            select(Run, Source.name, Vacancy.title)
            .join(Source, Source.id == Run.source_id)
            .outerjoin(Vacancy, Vacancy.id == Run.vacancy_id)
            .where(Run.status.in_(("queued", "running")))
            .order_by(Run.requested_at, Run.id)
            .limit(LIMIT)
        )
    ).all()
    return [_run_task(run, source_name, vacancy_title) for run, source_name, vacancy_title in rows]


async def _notification_task(session: AsyncSession) -> ActiveTask | None:
    batches = await run_notifications.pending_batches(session)
    if not batches:
        return None
    return ActiveTask(
        kind="notifications",
        title="Уведомления",
        status="queued",
        detail=f"К отправке: {len(batches)}",
        href="/runs",
    )


async def _dedup_task(session: AsyncSession, settings: Settings) -> ActiveTask | None:
    counts = await vacancy_views.dedup_counts(session, settings.dedup)
    if counts.stale <= 0:
        return None
    done = max(0, counts.total - counts.stale)
    return ActiveTask(
        kind="dedup",
        title="Пересчёт похожих",
        status="queued",
        detail=f"осталось {counts.stale}",
        progress=TaskProgress(done=done, total=counts.total),
        href="/settings/general",
    )


async def _metadata_task(session: AsyncSession, version: str | None) -> ActiveTask | None:
    """Vacancies extracted with another registry version (spec 007 §3.3, 013 §3, 022 §3.3)."""
    if version is None:
        return None
    total = await session.scalar(select(func.count()).select_from(Vacancy)) or 0
    stale = (
        await session.scalar(
            select(func.count())
            .select_from(Vacancy)
            .where(Vacancy.skills_version.is_distinct_from(version))
        )
        or 0
    )
    if stale <= 0:
        return None
    return ActiveTask(
        kind="metadata",
        title="Пересчёт метаданных",
        status="queued",
        detail=f"осталось {stale}",
        progress=TaskProgress(done=max(0, total - stale), total=total),
        href="/settings/general",
    )


async def _cover_letters(session: AsyncSession, limit: int) -> list[ActiveTask]:
    rows = (
        await session.execute(
            select(LlmGeneration, Vacancy.title)
            .outerjoin(Vacancy, Vacancy.id == LlmGeneration.vacancy_id)
            .where(LlmGeneration.status == "running")
            .order_by(LlmGeneration.created_at.desc(), LlmGeneration.id.desc())
            .limit(limit)
        )
    ).all()
    return [
        ActiveTask(
            kind="cover_letter",
            title="Сопроводительное",
            status="running",
            detail=_clip(vacancy_title) or "Генерация по профилю",
            href="/generations",
        )
        for _, vacancy_title in rows
    ]


async def _analyst(session: AsyncSession, limit: int, now: datetime) -> list[ActiveTask]:
    rows = list(
        await session.scalars(
            select(AnalystRun)
            .where(
                AnalystRun.status == "running",
                AnalystRun.created_at > now - ANALYST_STALE_AFTER,
            )
            .order_by(AnalystRun.created_at.desc(), AnalystRun.id.desc())
            .limit(limit)
        )
    )
    return [
        ActiveTask(
            kind="analyst",
            title="Вопрос аналитику",
            status="running",
            detail=_clip(run.question),
            href="/analyst",
        )
        for run in rows
    ]


async def _chats(session: AsyncSession, limit: int) -> list[ActiveTask]:
    rows = (
        await session.execute(
            select(ChatMessage, ChatThread)
            .join(ChatThread, ChatThread.id == ChatMessage.thread_id)
            .where(ChatMessage.status == "running")
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(limit)
        )
    ).all()
    return [
        ActiveTask(
            kind="chat",
            title="Ответ в чате",
            status="running",
            detail=_clip(thread.title),
            href=f"/vacancies/{thread.vacancy_id}/chat/{thread.id}" if thread.vacancy_id else None,
        )
        for _, thread in rows
    ]


async def _tailoring(session: AsyncSession, limit: int) -> list[ActiveTask]:
    rows = (
        await session.execute(
            select(CvAdaptation, Vacancy.title)
            .outerjoin(Vacancy, Vacancy.id == CvAdaptation.vacancy_id)
            .where(CvAdaptation.status == "running")
            .order_by(CvAdaptation.created_at.desc(), CvAdaptation.id.desc())
            .limit(limit)
        )
    ).all()
    return [
        ActiveTask(
            kind="tailor",
            title="Адаптация резюме",
            status="running",
            detail=_clip(vacancy_title) or "Подбор под вакансию",
            href=f"/cv/{adaptation.variant_id}/tailor",
        )
        for adaptation, vacancy_title in rows
    ]


async def _feed_reviews(session: AsyncSession, limit: int) -> list[ActiveTask]:
    rows = list(
        await session.scalars(
            select(FeedReviewRun)
            .where(FeedReviewRun.status.in_(("queued", "running")))
            .order_by(FeedReviewRun.created_at.desc(), FeedReviewRun.id.desc())
            .limit(limit)
        )
    )
    out = []
    for run in rows:
        total = int((run.counts or {}).get("total") or 0)
        done = int((run.counts or {}).get("processed") or 0)
        out.append(
            ActiveTask(
                kind="feed_review",
                title="Разбор ленты",
                status=run.status,
                detail=f"обработано {done} из {total}" if total else None,
                progress=TaskProgress(done=done, total=total or None),
                href=f"/chats/{run.thread_id}",
            )
        )
    return out


async def active_tasks(
    session: AsyncSession,
    settings: Settings,
    *,
    now: datetime | None = None,
    metadata_version: str | None = None,
) -> ActiveTasks:
    """Both sidebar groups: runs and everything else (spec 049 §3)."""
    now = now or datetime.now(UTC)
    runs = await _runs(session)
    tasks: list[ActiveTask] = []
    for task in (
        await _notification_task(session),
        await _dedup_task(session, settings),
        await _metadata_task(session, metadata_version),
    ):
        if task is not None:
            tasks.append(task)
    left = max(0, LIMIT - len(tasks))
    if left:
        for group in (
            await _cover_letters(session, left),
            await _analyst(session, left, now),
            await _chats(session, left),
            await _tailoring(session, left),
            await _feed_reviews(session, left),
        ):
            tasks.extend(group)
    return ActiveTasks(runs=runs, tasks=tasks[:LIMIT])
