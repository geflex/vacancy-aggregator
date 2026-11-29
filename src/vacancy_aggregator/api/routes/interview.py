"""Interview preparation (spec 026 §8.4): sessions, the stream of a step, the review plan.

The checkpointer and the models are dependencies: tests put an in-memory checkpointer and fake
models in.
"""

import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from vacancy_aggregator.api.deps import (
    LlmStoreDep,
    SecretStoreDep,
    Session,
    SessionDep,
    SessionFactory,
    SessionFactoryDep,
    SettingsDep,
    SkillStoreDep,
)
from vacancy_aggregator.api.schemas import (
    AnalystCommandRef,
    InterviewAnswerOut,
    InterviewAnswerPatch,
    InterviewAnswerSession,
    InterviewCreate,
    InterviewPlannedTopic,
    InterviewReply,
    InterviewSessionOut,
    InterviewSessionSummary,
    InterviewStatus,
    InterviewTopicAnswerOut,
    InterviewTopicOut,
    InterviewVacancyPlan,
)
from vacancy_aggregator.config import get_env
from vacancy_aggregator.config.models import InterviewSettings
from vacancy_aggregator.db.models import InterviewAnswer, InterviewSession
from vacancy_aggregator.domain import vacancies
from vacancy_aggregator.interview import checkpoint, service, store
from vacancy_aggregator.interview.graph import Reply
from vacancy_aggregator.interview.topics import TopicStat, unlearned
from vacancy_aggregator.skills.registry import key

router = APIRouter(tags=["interview"])


def get_interview_saver() -> service.Saver:
    url = get_env().database_url
    return lambda: checkpoint.saver(url)


def get_interview_writers(
    llm: LlmStoreDep, secrets: SecretStoreDep
) -> Callable[[InterviewSession], service.Writers]:
    """The models of a session's preset, looked up when the session goes on."""

    def make(row: InterviewSession) -> service.Writers:
        if row.command_id is None:
            raise service.InterviewUnavailable("сессия создана со старым пресетом, начните новую")
        return service.writers(service.prepare(llm.load(), secrets, row.command_id))

    return make


SaverDep = Annotated[service.Saver, Depends(get_interview_saver)]
WritersDep = Annotated[
    Callable[[InterviewSession], service.Writers], Depends(get_interview_writers)
]


def _line(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, default=str) + "\n").encode()


def _ndjson(events: AsyncIterator[dict[str, Any]]) -> StreamingResponse:
    async def body() -> AsyncIterator[bytes]:
        async for event in events:
            yield _line(event)

    return StreamingResponse(
        body(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/interview", response_model=InterviewStatus)
async def status(
    llm: LlmStoreDep, secrets: SecretStoreDep, settings: SettingsDep, session: SessionDep
) -> InterviewStatus:
    config = llm.load()
    reason = None
    try:
        service.prepare(config, secrets, None)
    except service.InterviewUnavailable as exc:
        reason = str(exc)
    now = datetime.now(UTC)
    due = sum(s.due_at <= now for s in (await store.stats(session)).values())
    s = settings.interview
    default_command = config.default_command("interview")
    return InterviewStatus(
        available=reason is None,
        reason=reason,
        commands=[
            AnalystCommandRef(id=c.id, title=c.title)
            for c in config.commands_of_kind("interview")
            if c.enabled
        ],
        default_command=default_command.id if default_command is not None else None,
        questions=s.questions,
        mode=s.mode,
        profile_context=s.profile_context,
        due_topics=due,
    )


@router.get("/interview/vacancies/{vacancy_id}/plan", response_model=InterviewVacancyPlan)
async def vacancy_plan(
    vacancy_id: int, session: SessionDep, skill_store: SkillStoreDep
) -> InterviewVacancyPlan:
    vacancy = await vacancies.find(session, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, "вакансия не найдена")
    topics, plan = await service.vacancy_plan(session, vacancy, skill_store.load())
    stats = await store.stats(session)
    seniority = (vacancy.effective_metadata or {}).get("seniority")
    own = {key(t.topic) for t in topics}
    return InterviewVacancyPlan(
        vacancy_id=vacancy.id,
        title=vacancy.effective_title,
        seniority=seniority if isinstance(seniority, str) else None,
        topics=[
            InterviewPlannedTopic(
                topic=p.topic,
                weight=p.weight,
                difficulty=p.difficulty,
                due=p.due,
                weak=bool((st := stats.get(key(p.topic))) and st.weak),
                in_vacancy=key(p.topic) in own,
            )
            for p in plan
        ],
    )


@router.post("/interview/sessions")
async def create_session(
    body: InterviewCreate,
    llm: LlmStoreDep,
    secrets: SecretStoreDep,
    settings: SettingsDep,
    skill_store: SkillStoreDep,
    factory: SessionFactoryDep,
    saver: SaverDep,
    make_writers: WritersDep,
) -> StreamingResponse:
    try:
        prepared = service.prepare(llm.load(), secrets, body.command_id)
        session_id = await service.create(
            factory,
            prepared,
            skill_store.load(),
            settings.interview,
            vacancy_id=body.vacancy_id,
            topics=body.topics,
            questions=body.questions,
            mode=body.mode,
            profile_context=body.profile_context,
            note=body.note,
        )
    except service.InterviewUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    except service.InterviewError as exc:
        raise HTTPException(422, str(exc)) from exc

    async def events() -> AsyncIterator[dict[str, Any]]:
        yield {"session_id": session_id}
        async for event in service.run(
            factory,
            settings.interview,
            session_id,
            "start",
            saver=saver,
            make_writers=make_writers,
        ):
            yield event

    return _ndjson(events())


async def _step(
    session: Session,
    session_id: int,
    factory: SessionFactory,
    settings: InterviewSettings,
    action: service.Action,
    saver: service.Saver,
    make_writers: Callable[[InterviewSession], service.Writers],
    reply: Reply | None = None,
) -> StreamingResponse:
    try:
        await store.get(session, session_id)
    except store.SessionNotFound as exc:
        raise HTTPException(404, "сессия не найдена") from exc
    return _ndjson(
        service.run(
            factory,
            settings,
            session_id,
            action,
            saver=saver,
            make_writers=make_writers,
            reply=reply,
        )
    )


@router.post("/interview/sessions/{session_id}/answer")
async def answer(
    session_id: int,
    body: InterviewReply,
    session: SessionDep,
    factory: SessionFactoryDep,
    settings: SettingsDep,
    saver: SaverDep,
    make_writers: WritersDep,
) -> StreamingResponse:
    text = (body.answer or "").strip()
    if not body.dont_know and not text:
        raise HTTPException(422, "пустой ответ: напишите его или нажмите «Не знаю»")
    reply: Reply = {"dont_know": True} if body.dont_know else {"answer": text}
    action: service.Action = "dont_know" if body.dont_know else "answer"
    return await _step(
        session, session_id, factory, settings.interview, action, saver, make_writers, reply
    )


@router.post("/interview/sessions/{session_id}/continue")
async def go_on(
    session_id: int,
    session: SessionDep,
    factory: SessionFactoryDep,
    settings: SettingsDep,
    saver: SaverDep,
    make_writers: WritersDep,
) -> StreamingResponse:
    return await _step(
        session, session_id, factory, settings.interview, "continue", saver, make_writers
    )


@router.post("/interview/sessions/{session_id}/finish")
async def finish(
    session_id: int,
    session: SessionDep,
    factory: SessionFactoryDep,
    settings: SettingsDep,
    saver: SaverDep,
    make_writers: WritersDep,
) -> StreamingResponse:
    return await _step(
        session, session_id, factory, settings.interview, "finish", saver, make_writers
    )


def _summary(row: store.SessionRow) -> dict[str, Any]:
    s = row.session
    fields = InterviewSessionSummary.model_fields.keys() - {"answered", "avg_score", "topics"}
    return {
        **{f: getattr(s, f) for f in fields},
        "topics": [t["topic"] for t in s.topics or []],
        "answered": row.answered,
        "avg_score": round(row.avg_score, 2) if row.avg_score is not None else None,
    }


@router.get("/interview/sessions", response_model=list[InterviewSessionSummary])
async def list_sessions(
    factory: SessionFactoryDep,
    settings: SettingsDep,
    saver: SaverDep,
    vacancy_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[InterviewSessionSummary]:
    await service.abandon_stale(factory, settings.interview, saver)
    async with factory() as session:
        rows = await store.sessions(session, vacancy_id=vacancy_id, limit=limit)
    return [InterviewSessionSummary(**_summary(r)) for r in rows]


def _answer_out(a: InterviewAnswer) -> InterviewAnswerOut:
    return InterviewAnswerOut(
        **{f: getattr(a, f) for f in InterviewAnswerOut.model_fields if f != "missing"},
        missing=[str(m) for m in a.missing or []],
    )


@router.get("/interview/sessions/{session_id}", response_model=InterviewSessionOut)
async def get_session(session_id: int, session: SessionDep, saver: SaverDep) -> InterviewSessionOut:
    try:
        row = await store.get(session, session_id)
    except store.SessionNotFound as exc:
        raise HTTPException(404, "сессия не найдена") from exc
    answers = await store.answers(session, session_id)
    scores = [a.score for a in answers if a.score is not None]
    summary = _summary(
        store.SessionRow(row, len(scores), sum(scores) / len(scores) if scores else None)
    )
    detail = {
        f: getattr(row, f)
        for f in InterviewSessionOut.model_fields.keys()
        - InterviewSessionSummary.model_fields.keys()
        - {"state", "answers"}
    }
    summary["topics"] = row.topics
    return InterviewSessionOut(
        **summary,
        **detail,
        state=await service.state_of(saver, row),
        answers=[_answer_out(a) for a in answers],
    )


@router.delete("/interview/sessions/{session_id}", status_code=204)
async def delete_session(
    session_id: int, session: SessionDep, settings: SettingsDep, saver: SaverDep
) -> None:
    try:
        await store.delete_session(session, session_id, settings.interview)
    except store.SessionNotFound as exc:
        raise HTTPException(404, "сессия не найдена") from exc
    await service.drop_thread(saver, session_id)


@router.get("/interview/answers", response_model=list[InterviewTopicAnswerOut])
async def topic_answers(
    session: SessionDep, topic: Annotated[str, Query(min_length=1, max_length=200)]
) -> list[InterviewTopicAnswerOut]:
    """The questions on a topic from every session, newest first (spec 026 §8.5). The topic is a
    query parameter: a skill's name may hold «/». The grades of an exam still going are not
    given away (§2.1)."""
    out = []
    for answer, row in await store.topic_answers(session, topic):
        item = _answer_out(answer)
        if row.mode == "exam" and row.status == "active":
            item = item.model_copy(
                update={"score": None, "correct": "", "missing": [], "reference": ""}
            )
        meta = InterviewAnswerSession(
            **{f: getattr(row, f) for f in InterviewAnswerSession.model_fields}
        )
        out.append(InterviewTopicAnswerOut(**item.model_dump(), session=meta))
    return out


@router.patch("/interview/answers/{answer_id}", response_model=InterviewAnswerOut)
async def mark_answer(
    answer_id: int, body: InterviewAnswerPatch, session: SessionDep
) -> InterviewAnswerOut:
    try:
        row = await store.mark_answer(
            session, answer_id, wrong=body.wrong_grade, comment=body.comment
        )
    except store.AnswerNotFound as exc:
        raise HTTPException(404, "ответ не найден") from exc
    return _answer_out(row)


def _topic_out(stat: TopicStat, now: datetime) -> InterviewTopicOut:
    return InterviewTopicOut(
        topic=stat.topic,
        answers=stat.answers,
        dont_know=stat.dont_know,
        avg_score=round(stat.avg_score, 2),
        weakness=round(stat.weakness, 2),
        weak=stat.weak,
        unlearned=unlearned(stat.answers, stat.dont_know),
        last_difficulty=stat.last_difficulty,
        box=stat.box,
        due_at=stat.due_at,
        due=stat.due_at <= now,
    )


@router.get("/interview/topics", response_model=list[InterviewTopicOut])
async def topics(session: SessionDep) -> list[InterviewTopicOut]:
    now = datetime.now(UTC)
    stats = sorted((await store.stats(session)).values(), key=lambda s: s.due_at)
    return [_topic_out(s, now) for s in stats]
