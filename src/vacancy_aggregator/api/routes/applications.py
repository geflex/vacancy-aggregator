"""Applications: apply, stages, outcomes, timeline, resume, board (spec 002)."""

from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.api.deps import ResumesDep, SessionDep, SkillStoreDep
from vacancy_aggregator.api.routes.cv import http_error as cv_http
from vacancy_aggregator.api.schemas import (
    ApplicationCatalog,
    ApplicationEventOut,
    ApplicationOut,
    BoardItem,
    CatalogItem,
    CvVariantRef,
    OutcomeChange,
    ResumeOut,
    StageChange,
    VacancyItem,
)
from vacancy_aggregator.companies.registry import norms_of_companies, vacancy_norm
from vacancy_aggregator.db.models import (
    Application,
    ApplicationEvent,
    Company,
    CompanyName,
    CvDocument,
    CvFile,
    CvSnapshot,
    CvVariant,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain import applications as domain
from vacancy_aggregator.domain import cv_documents, generations
from vacancy_aggregator.domain import cv_library as library
from vacancy_aggregator.domain.applications import ApplicationError
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.domain.feed import group_application, is_group_representative

router = APIRouter(tags=["applications"])

_CHUNK = 64 * 1024
CANDIDATES_LIMIT = 500


async def application_out(session: AsyncSession, vacancy_id: int) -> ApplicationOut | None:
    application = await domain.get_application(session, vacancy_id)
    if application is None:
        return None
    events = await domain.events(session, application.id)
    variant = (
        await session.get(CvVariant, application.cv_variant_id)
        if application.cv_variant_id
        else None
    )
    snapshot = (
        await session.get(CvSnapshot, application.cv_snapshot_id)
        if application.cv_snapshot_id
        else None
    )
    item = await session.get(CvFile, application.cv_file_id) if application.cv_file_id else None
    document = (
        await session.get(CvDocument, snapshot.document_id)
        if snapshot is not None and snapshot.document_id
        else None
    )
    return ApplicationOut(
        vacancy_id=application.vacancy_id,  # the member it was made through
        applied_at=application.applied_at,
        stage=application.stage,
        outcome=application.outcome,
        cover_letter=application.cover_letter,
        resume=ResumeOut(
            name=application.resume_name,
            content_type=application.resume_type,
            size=application.resume_size,
            source_name=application.resume_source_name,
        ),
        cv_variant=CvVariantRef(id=variant.id, name=variant.name) if variant else None,
        cv_snapshot=_ref(snapshot),
        cv_file=_ref(item),
        cv_document=_ref(document),
        events=[ApplicationEventOut.model_validate(e, from_attributes=True) for e in events],
        can_cancel=len(events) <= 1,
    )


def _ref(item: CvSnapshot | CvFile | CvDocument | None) -> CvVariantRef | None:
    return CvVariantRef(id=item.id, name=item.name) if item else None


async def _vacancy(session: AsyncSession, vacancy_id: int) -> Vacancy:
    vacancy = await session.get(Vacancy, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, "vacancy not found")
    return vacancy


def _http(exc: ApplicationError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


async def _out(session: AsyncSession, vacancy_id: int) -> ApplicationOut:
    out = await application_out(session, vacancy_id)
    if out is None:
        raise HTTPException(404, "на вакансию нет отклика")
    return out


@router.get("/applications/catalog", response_model=ApplicationCatalog)
async def catalog() -> ApplicationCatalog:
    """Priority levels, stages and outcomes with their labels: the UI builds controls from it."""
    return ApplicationCatalog(
        priorities=[CatalogItem(value=v, label=lb) for v, lb in domain.PRIORITY_LEVELS.items()],
        stages=[CatalogItem(value=v, label=lb) for v, lb in domain.STAGES.items()],
        outcomes=[CatalogItem(value=v, label=lb) for v, lb in domain.OUTCOMES.items()],
    )


@router.post("/vacancies/{vacancy_id}/application", response_model=ApplicationOut, status_code=201)
async def apply(
    session: SessionDep,
    resumes: ResumesDep,
    skill_store: SkillStoreDep,
    vacancy_id: int,
    resume: Annotated[UploadFile | None, File()] = None,
    cv_variant_id: Annotated[int | None, Form()] = None,
    cv_snapshot_id: Annotated[int | None, Form()] = None,
    cv_file_id: Annotated[int | None, Form()] = None,
    cv_document_id: Annotated[int | None, Form()] = None,
    cover_letter: Annotated[str, Form()] = "",
    generation_id: Annotated[int | None, Form()] = None,
) -> ApplicationOut:
    """The resume is a variant or a TeX document (their snapshot goes to the library), an
    existing snapshot, a new file or a library file (spec 016 §3.2, §4.2; 020 §6)."""
    await _vacancy(session, vacancy_id)
    given = [
        x is not None for x in (resume, cv_variant_id, cv_snapshot_id, cv_file_id, cv_document_id)
    ]
    if sum(given) != 1:
        raise HTTPException(422, "резюме: нужен файл, вариант, TeX-документ или снимок резюме")

    async def chunks():
        assert resume is not None
        while chunk := await resume.read(_CHUNK):
            yield chunk

    written: list[str] = []
    try:
        if await domain.get_application(session, vacancy_id) is not None:
            raise ApplicationError(409, domain.ALREADY_APPLIED)
        source = None
        snapshot_id = file_id = None
        variant_id = cv_variant_id
        try:
            if cv_variant_id is not None:
                variant = await session.get(CvVariant, cv_variant_id)
                if variant is None:
                    raise ApplicationError(422, "вариант резюме не найден")
                snapshot, written = await library.snapshot_of(
                    session, resumes, variant, skill_store.load()
                )
                stored, source = library.snapshot_files(snapshot)
                snapshot_id = snapshot.id
            elif cv_document_id is not None:
                document = await cv_documents.get(session, cv_document_id)
                snapshot, written = await library.snapshot_of_document(
                    session, resumes, document, skill_store.load()
                )
                stored, source = library.snapshot_files(snapshot)
                snapshot_id = snapshot.id
            elif cv_snapshot_id is not None:
                snapshot = await library.get_snapshot(session, cv_snapshot_id)
                stored, source = library.snapshot_files(snapshot)
                snapshot_id, variant_id = snapshot.id, snapshot.cv_variant_id
            elif cv_file_id is not None:
                item = await library.get_file(session, cv_file_id)
                stored, file_id = library.file_stored(item), item.id
            else:
                assert resume is not None
                item, written = await library.add_file(
                    session,
                    resumes,
                    resume.filename or "resume",
                    resume.content_type or "application/octet-stream",
                    chunks(),
                    origin="application",
                )
                stored, file_id = library.file_stored(item), item.id
        except CvError as exc:
            raise cv_http(exc) from exc
        await domain.apply(
            session,
            vacancy_id,
            stored,
            cover_letter,
            variant_id,
            source,
            cv_snapshot_id=snapshot_id,
            cv_file_id=file_id,
        )
        if generation_id is not None:  # the letter came from this generation (spec 015)
            await generations.mark_applied(session, generation_id, vacancy_id)
    except BaseException as exc:
        for path in written:
            resumes.delete(path)
        if isinstance(exc, ApplicationError):
            raise _http(exc) from exc
        raise
    return await _out(session, vacancy_id)


@router.get("/vacancies/{vacancy_id}/application", response_model=ApplicationOut)
async def get_application(session: SessionDep, vacancy_id: int) -> ApplicationOut:
    return await _out(session, vacancy_id)


@router.delete("/vacancies/{vacancy_id}/application", status_code=204)
async def cancel(
    session: SessionDep, resumes: ResumesDep, tasks: BackgroundTasks, vacancy_id: int
) -> None:
    try:
        released = await domain.cancel(session, vacancy_id)
    except ApplicationError as exc:
        raise _http(exc) from exc
    for path in await library.release(session, released):
        tasks.add_task(resumes.delete, path)  # after the transaction is committed


@router.post("/vacancies/{vacancy_id}/application/stage", response_model=ApplicationOut)
async def set_stage(session: SessionDep, vacancy_id: int, body: StageChange) -> ApplicationOut:
    try:
        await domain.set_stage(session, vacancy_id, body.stage, body.comment)
    except ApplicationError as exc:
        raise _http(exc) from exc
    return await _out(session, vacancy_id)


@router.post("/vacancies/{vacancy_id}/application/outcome", response_model=ApplicationOut)
async def set_outcome(session: SessionDep, vacancy_id: int, body: OutcomeChange) -> ApplicationOut:
    try:
        await domain.set_outcome(session, vacancy_id, body.outcome, body.comment)
    except ApplicationError as exc:
        raise _http(exc) from exc
    return await _out(session, vacancy_id)


@router.get("/vacancies/{vacancy_id}/application/resume")
async def download_resume(
    session: SessionDep, resumes: ResumesDep, vacancy_id: int
) -> FileResponse:
    application = await domain.get_application(session, vacancy_id)
    if application is None:
        raise HTTPException(404, "на вакансию нет отклика")
    path = resumes.path(application.resume_path)
    if not path.is_file():
        raise HTTPException(404, "файл резюме не найден")
    return FileResponse(path, media_type=application.resume_type, filename=application.resume_name)


@router.get("/vacancies/{vacancy_id}/application/resume-source")
async def download_resume_source(
    session: SessionDep, resumes: ResumesDep, vacancy_id: int
) -> FileResponse:
    """The source a variant's snapshot was built from (spec 010 §4)."""
    application = await domain.get_application(session, vacancy_id)
    if application is None:
        raise HTTPException(404, "на вакансию нет отклика")
    if not application.resume_source_path:
        raise HTTPException(404, "у резюме отклика нет исходника")
    path = resumes.path(application.resume_source_path)
    if not path.is_file():
        raise HTTPException(404, "файл исходника не найден")
    return FileResponse(
        path,
        media_type=application.resume_source_type or "text/plain",
        filename=application.resume_source_name,
    )


def _board_filters(stmt: Any, source_id: str | None, priority: list[int], q: str | None) -> Any:
    if source_id:
        stmt = stmt.where(Vacancy.source_id == source_id)
    if priority:
        stmt = stmt.where(VacancyGroup.priority.in_(priority))
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(
            or_(
                Vacancy.effective_title.ilike(pattern),
                Vacancy.effective_metadata["company"].astext.ilike(pattern),
                # by the company's canonical name or any spelling (spec 021 §4.1)
                vacancy_norm().in_(
                    norms_of_companies(
                        union(
                            select(CompanyName.company_id).where(CompanyName.name.ilike(pattern)),
                            select(Company.id).where(Company.name.ilike(pattern)),
                        )
                    )
                ),
            )
        )
    return stmt


@router.get("/applications", response_model=list[BoardItem])
async def board(
    session: SessionDep,
    source_id: str | None = None,
    priority: Annotated[list[int], Query()] = [],  # noqa: B006
    q: str | None = None,
) -> list[BoardItem]:
    """Vacancies with an application, for the board (spec 002 §4.3)."""
    from vacancy_aggregator.api.routes.vacancies import _items

    last_event = (
        select(func.max(ApplicationEvent.created_at))
        .where(ApplicationEvent.application_id == Application.id)
        .scalar_subquery()
    )
    stmt = (
        select(Vacancy, Application.applied_at, last_event.label("last_event_at"))
        .join(Application, Application.vacancy_id == Vacancy.id)
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .order_by(func.coalesce(VacancyGroup.priority, 0).desc(), last_event.desc())
    )
    rows = (await session.execute(_board_filters(stmt, source_id, priority, q))).all()
    items = await _items(session, [r.Vacancy for r in rows])
    return [
        BoardItem(vacancy=item, applied_at=r.applied_at, last_event_at=r.last_event_at)
        for item, r in zip(items, rows, strict=True)
    ]


@router.get("/applications/candidates", response_model=list[VacancyItem])
async def candidates(
    session: SessionDep,
    source_id: str | None = None,
    priority: Annotated[list[int], Query()] = [],  # noqa: B006
    q: str | None = None,
) -> list[VacancyItem]:
    """The board's first column: vacancies with a priority and no application yet, by priority,
    newest first within a level (spec 002 §4.3)."""
    from vacancy_aggregator.api.routes.vacancies import _items

    stmt = (
        select(Vacancy)
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .where(VacancyGroup.priority.is_not(None), ~group_application().exists())
        .where(VacancyGroup.hidden.is_(False))
        .order_by(
            VacancyGroup.priority.desc(),
            func.coalesce(Vacancy.published_at, Vacancy.first_seen_at).desc(),
            Vacancy.id.desc(),
        )
        .limit(CANDIDATES_LIMIT)
    )
    if not source_id:  # a group once, like in the common feed (spec 002 §4.3)
        stmt = stmt.where(is_group_representative())
    vacancies = list(await session.scalars(_board_filters(stmt, source_id, priority, q)))
    return await _items(session, vacancies)
