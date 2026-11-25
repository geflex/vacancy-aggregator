"""Applications: apply, stages, outcomes, timeline, resume, board (spec 002)."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from vacancy_aggregator.api.deps import ResumesDep, Session, SessionDep, SkillStoreDep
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
from vacancy_aggregator.db.models import (
    CvDocument,
    CvFile,
    CvSnapshot,
    Vacancy,
)
from vacancy_aggregator.domain import applications as domain
from vacancy_aggregator.domain import board as board_queries
from vacancy_aggregator.domain import cover_letter_draft, cv_documents, generations
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain import cv_library as library
from vacancy_aggregator.domain.applications import ApplicationError
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.domain.vacancies import find as find_vacancy

router = APIRouter(tags=["applications"])

_CHUNK = 64 * 1024


async def application_out(session: Session, vacancy_id: int) -> ApplicationOut | None:
    application = await domain.get_application(session, vacancy_id)
    if application is None:
        return None
    events = await domain.events(session, application.id)
    refs = await domain.resume_refs(session, application)
    variant = refs.variant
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
        cv_snapshot=_ref(refs.snapshot),
        cv_file=_ref(refs.file),
        cv_document=_ref(refs.document),
        events=[ApplicationEventOut.model_validate(e, from_attributes=True) for e in events],
        can_cancel=len(events) <= 1,
    )


def _ref(item: CvSnapshot | CvFile | CvDocument | None) -> CvVariantRef | None:
    return CvVariantRef(id=item.id, name=item.name) if item else None


async def _vacancy(session: Session, vacancy_id: int) -> Vacancy:
    vacancy = await find_vacancy(session, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, "vacancy not found")
    return vacancy


def _http(exc: ApplicationError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


async def _out(session: Session, vacancy_id: int) -> ApplicationOut:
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
    allow_single_language: Annotated[bool, Form()] = False,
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
                try:
                    variant = await cv_domain.get_variant(session, cv_variant_id)
                except CvError:
                    raise ApplicationError(422, "вариант резюме не найден") from None
                snapshot, written = await library.snapshot_of(
                    session,
                    resumes,
                    variant,
                    skill_store.load(),
                    allow_single_language=allow_single_language,
                )
                stored, source = library.snapshot_files(snapshot)
                snapshot_id = snapshot.id
            elif cv_document_id is not None or (
                resume is not None and cv_documents.is_tex(resume.filename or "")
            ):
                if cv_document_id is not None:
                    document = await cv_documents.get(session, cv_document_id)
                else:  # a `.tex` file: a document for this vacancy, sent as one (spec 020 §6)
                    assert resume is not None
                    content = await resume.read(cv_documents.MAX_UPLOAD_BYTES + 1)
                    document = await cv_documents.upload(
                        session, resume.filename or "", content, vacancy_id=vacancy_id
                    )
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
        # The draft became the application's letter (spec 046 §3.4): the same transaction.
        await cover_letter_draft.delete(session, vacancy_id)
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


@router.get("/applications", response_model=list[BoardItem])
async def board(
    session: SessionDep,
    source_id: str | None = None,
    priority: Annotated[list[int], Query()] = [],  # noqa: B006
    q: str | None = None,
) -> list[BoardItem]:
    """Vacancies with an application, for the board (spec 002 §4.3)."""
    from vacancy_aggregator.api.routes.vacancies import _items

    rows = await board_queries.applied(session, source_id, priority, q)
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

    vacancies = await board_queries.candidates(session, source_id, priority, q)
    return await _items(session, vacancies)
