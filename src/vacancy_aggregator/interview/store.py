"""The interview tables (spec 026 §7): sessions, questions with their grades, topic statistics.

Statistics are a replay of the graded answers of finished sessions (`done`, `stopped`), so they
are recomputed for the topics a finished or deleted session touched (§3.4).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import InterviewSettings
from vacancy_aggregator.db.models import InterviewAnswer, InterviewSession, InterviewTopic
from vacancy_aggregator.interview.graph import AskedItem, Graded, Usage, add_usage
from vacancy_aggregator.interview.topics import Answered, TopicStat, topic_stat, unlearned
from vacancy_aggregator.skills.registry import key

FINISHED = ("done", "stopped")
HISTORY_SUBTOPICS = 10  # subtopics of the last sessions shown to the question's prompt, a topic


class SessionNotFound(LookupError):
    pass


class AnswerNotFound(LookupError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


async def get(session: AsyncSession, session_id: int) -> InterviewSession:
    row = await session.get(InterviewSession, session_id)
    if row is None:
        raise SessionNotFound(session_id)
    return row


async def answers(session: AsyncSession, session_id: int) -> list[InterviewAnswer]:
    stmt = (
        select(InterviewAnswer)
        .where(InterviewAnswer.session_id == session_id)
        .order_by(InterviewAnswer.n)
    )
    return list(await session.scalars(stmt))


async def create(session: AsyncSession, **fields: Any) -> InterviewSession:
    row = InterviewSession(status="active", **fields)
    session.add(row)
    await session.flush()
    return row


async def save_question(
    session: AsyncSession, session_id: int, item: AskedItem, usage: Usage
) -> None:
    """The question waiting for its answer with the usage of its `ask` (§7.1); a repeated step
    overwrites both, not adds one."""
    values = {
        "topic": item["topic"],
        "subtopic": item["subtopic"],
        "difficulty": item["difficulty"],
        "question": item["question"],
        "answer": None,
        "score": None,
        "correct": "",
        "missing": [],
        "reference": "",
        "asked_at": _now(),
        "answered_at": None,
        "usage": {"ask": usage},
    }
    stmt = insert(InterviewAnswer).values(session_id=session_id, n=item["n"], **values)
    await session.execute(
        stmt.on_conflict_do_update(constraint="uq_interview_answers_session_n", set_=values)
    )
    await _touch(session, session_id)


async def save_grade(session: AsyncSession, session_id: int, graded: Graded) -> None:
    """The grade; its usage (§7.1) is added to the question's `ask`."""
    usage = func.coalesce(InterviewAnswer.usage, literal({}, JSONB)).op("||")(
        literal(graded.get("usage", {}), JSONB)
    )
    await session.execute(
        update(InterviewAnswer)
        .where(InterviewAnswer.session_id == session_id, InterviewAnswer.n == graded["n"])
        .values(
            answer=graded["answer"],
            score=graded["score"],
            correct=graded["correct"],
            missing=graded["missing"],
            reference=graded["reference"],
            answered_at=_now(),
            usage=usage,
        )
    )
    await _touch(session, session_id)


async def _touch(session: AsyncSession, session_id: int) -> None:
    await session.execute(
        update(InterviewSession).where(InterviewSession.id == session_id).values(updated_at=_now())
    )


async def add_tokens(session: AsyncSession, session_id: int, tokens: dict[str, Usage]) -> None:
    """The session's usage by step (§7.1) plus a request's."""
    row = await get(session, session_id)
    row.tokens = add_usage(row.tokens or {}, tokens)
    await session.flush()


# --- statistics ----------------------------------------------------------------------------------


async def stats(session: AsyncSession) -> dict[str, TopicStat]:
    """Every topic's statistics by skill key."""
    rows = await session.scalars(select(InterviewTopic))
    return {
        key(r.topic): TopicStat(
            r.topic, r.answers, r.dont_know, r.avg_score, r.last_difficulty, r.box, r.due_at
        )
        for r in rows
    }


async def recompute(
    session: AsyncSession, topics: Iterable[str], settings: InterviewSettings
) -> dict[str, TopicStat]:
    """The topics' statistics replayed from the answers of finished sessions; a topic left
    without answers is removed."""
    names = sorted(set(topics))
    if not names:
        return {}
    stmt = (
        select(InterviewAnswer, InterviewSession.id, InterviewSession.finished_at)
        .join(InterviewSession, InterviewSession.id == InterviewAnswer.session_id)
        .where(
            InterviewAnswer.topic.in_(names),
            InterviewAnswer.score.is_not(None),
            InterviewSession.status.in_(FINISHED),
        )
        .order_by(InterviewSession.finished_at, InterviewAnswer.n)
    )
    by_topic: dict[str, list[Answered]] = {}
    for answer, session_id, finished_at in await session.execute(stmt):
        if answer.score is None:  # filtered out above
            continue
        by_topic.setdefault(answer.topic, []).append(
            Answered(
                session_id=session_id,
                session_end=finished_at or answer.answered_at or _now(),
                score=answer.score,
                difficulty=answer.difficulty,
                dont_know=answer.answer is None,
            )
        )
    out: dict[str, TopicStat] = {}
    for name in names:
        stat = topic_stat(name, by_topic.get(name, []), settings.intervals, settings.window)
        if stat is None:
            await session.execute(delete(InterviewTopic).where(InterviewTopic.topic == name))
            continue
        out[name] = stat
        values = {
            "answers": stat.answers,
            "dont_know": stat.dont_know,
            "avg_score": stat.avg_score,
            "last_difficulty": stat.last_difficulty,
            "box": stat.box,
            "due_at": stat.due_at,
            "updated_at": _now(),
        }
        stmt_up = insert(InterviewTopic).values(topic=name, **values)
        await session.execute(stmt_up.on_conflict_do_update(index_elements=["topic"], set_=values))
    return out


async def history(
    session: AsyncSession, topics: Sequence[str], exclude_session: int | None = None
) -> dict[str, list[str]]:
    """Subtopics asked by topic in the last sessions, newest first (not to repeat them)."""
    if not topics:
        return {}
    stmt = (
        select(InterviewAnswer.topic, InterviewAnswer.subtopic)
        .where(InterviewAnswer.topic.in_(list(topics)), InterviewAnswer.subtopic != "")
        .order_by(InterviewAnswer.asked_at.desc())
    )
    if exclude_session is not None:
        stmt = stmt.where(InterviewAnswer.session_id != exclude_session)
    out: dict[str, list[str]] = {}
    for topic, subtopic in await session.execute(stmt):
        seen = out.setdefault(topic, [])
        if subtopic not in seen and len(seen) < HISTORY_SUBTOPICS:
            seen.append(subtopic)
    return out


# --- finishing -----------------------------------------------------------------------------------


async def finish(
    session: AsyncSession,
    session_id: int,
    status: str,
    reason: str | None,
    settings: InterviewSettings,
) -> dict[str, Any]:
    """The session's end: a question left without an answer goes away; the touched topics are
    recomputed; the summary by topic."""
    await session.execute(
        delete(InterviewAnswer).where(
            InterviewAnswer.session_id == session_id, InterviewAnswer.answered_at.is_(None)
        )
    )
    row = await get(session, session_id)
    row.status, row.finished_at = status, _now()
    await session.flush()
    rows = await answers(session, session_id)
    topics: dict[str, list[InterviewAnswer]] = {}
    for a in rows:
        topics.setdefault(a.topic, []).append(a)
    new = await recompute(session, topics, settings)
    summary_topics = []
    for name, items in topics.items():
        scores = [a.score for a in items if a.score is not None]
        dont_know = sum(a.answer is None for a in items)
        stat = new.get(name)
        summary_topics.append(
            {
                "topic": name,
                "answers": len(items),
                "avg_score": round(sum(scores) / len(scores), 2) if scores else None,
                "difficulty": items[-1].difficulty,
                "dont_know": dont_know,
                "unlearned": unlearned(len(items), dont_know),
                "box": stat.box if stat else None,
                "due_at": stat.due_at.isoformat() if stat else None,
            }
        )
    summary = {"topics": summary_topics, "reason": reason}
    row.summary = summary
    await session.flush()
    return summary


async def delete_session(
    session: AsyncSession, session_id: int, settings: InterviewSettings
) -> None:
    """The session with its answers; its topics are recomputed if it counted."""
    row = await get(session, session_id)
    counted = row.status in FINISHED
    topics = {a.topic for a in await answers(session, session_id)}
    await session.delete(row)
    await session.flush()
    if counted:
        await recompute(session, topics, settings)


async def abandon_stale(session: AsyncSession, older_than: timedelta) -> list[int]:
    """Active sessions untouched for too long become `abandoned`; their ids (to drop the
    graph's threads)."""
    result = await session.execute(
        update(InterviewSession)
        .where(
            InterviewSession.status == "active",
            InterviewSession.updated_at < _now() - older_than,
        )
        .values(status="abandoned", finished_at=_now())
        .returning(InterviewSession.id)
    )
    return list(result.scalars())


# --- lists ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SessionRow:
    session: InterviewSession
    answered: int
    avg_score: float | None


async def sessions(
    session: AsyncSession, *, vacancy_id: int | None = None, limit: int = 200
) -> list[SessionRow]:
    """Newest first, with the number of answers and their mean score."""
    counts = (
        select(
            InterviewAnswer.session_id,
            func.count(InterviewAnswer.score).label("answered"),
            func.avg(InterviewAnswer.score).label("avg_score"),
        )
        .group_by(InterviewAnswer.session_id)
        .subquery()
    )
    stmt = (
        select(InterviewSession, counts.c.answered, counts.c.avg_score)
        .outerjoin(counts, counts.c.session_id == InterviewSession.id)
        .order_by(InterviewSession.id.desc())
        .limit(limit)
    )
    if vacancy_id is not None:
        stmt = stmt.where(InterviewSession.vacancy_id == vacancy_id)
    return [
        SessionRow(row, answered or 0, float(avg) if avg is not None else None)
        for row, answered, avg in await session.execute(stmt)
    ]


async def topic_answers(
    session: AsyncSession, topic: str, *, limit: int = 500
) -> list[tuple[InterviewAnswer, InterviewSession]]:
    """The questions on a topic from every session with their session, newest first (§8.5)."""
    stmt = (
        select(InterviewAnswer, InterviewSession)
        .join(InterviewSession, InterviewSession.id == InterviewAnswer.session_id)
        .where(InterviewAnswer.topic == topic)
        .order_by(InterviewAnswer.asked_at.desc(), InterviewAnswer.id.desc())
        .limit(limit)
    )
    return [(a, s) for a, s in await session.execute(stmt)]


async def topics(session: AsyncSession) -> list[InterviewTopic]:
    return list(await session.scalars(select(InterviewTopic).order_by(InterviewTopic.due_at)))


async def mark_answer(
    session: AsyncSession, answer_id: int, *, wrong: bool, comment: str
) -> InterviewAnswer:
    row = await session.get(InterviewAnswer, answer_id)
    if row is None:
        raise AnswerNotFound(answer_id)
    row.wrong_grade, row.wrong_comment = wrong, comment if wrong else ""
    await session.flush()
    return row
