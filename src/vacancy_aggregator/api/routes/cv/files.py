"""Library files (spec 016)."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from vacancy_aggregator.api.deps import ResumesDep, SessionDep
from vacancy_aggregator.api.routes.cv._common import http_error
from vacancy_aggregator.api.routes.cv.library import _applications, _lib, _stored
from vacancy_aggregator.api.schemas import (
    CvFileOut,
    CvFilePatch,
)
from vacancy_aggregator.db.models import CvFile
from vacancy_aggregator.domain import cv_library as library
from vacancy_aggregator.domain.applications import ApplicationError
from vacancy_aggregator.domain.cv import CvError

router = APIRouter(prefix="/cv", tags=["cv"])


async def _file_out(session: SessionDep, item: CvFile, *, applications: bool = True) -> CvFileOut:
    return CvFileOut(
        id=item.id,
        name=item.name,
        filename=item.filename,
        content_type=item.content_type,
        size=item.size,
        lang=item.lang,
        level=item.level,
        direction=item.direction,
        note=item.note,
        origin=item.origin,
        created_at=item.created_at,
        updated_at=item.updated_at,
        applications=(
            _applications(await library.file_applications(session, item.id)) if applications else []
        ),
    )


@router.get("/files", response_model=list[CvFileOut])
async def list_files(session: SessionDep) -> list[CvFileOut]:
    """For the application dialog (spec 016 §8): newest first, without applications."""
    rows = await library.all_files(session)
    return [await _file_out(session, f, applications=False) for f in rows]


@router.post("/files", response_model=CvFileOut, status_code=201)
async def upload_file(
    session: SessionDep,
    resumes: ResumesDep,
    file: Annotated[UploadFile, File()],
    name: Annotated[str | None, Form()] = None,
    lang: Annotated[str | None, Form()] = None,
    level: Annotated[str | None, Form()] = None,
    direction: Annotated[str | None, Form()] = None,
) -> CvFileOut:
    """«Загрузить файл» in the library (spec 016 §4.2)."""

    async def chunks():
        while chunk := await file.read(64 * 1024):
            yield chunk

    try:
        item, _ = await library.add_file(
            session,
            resumes,
            file.filename or "resume",
            file.content_type or "application/octet-stream",
            chunks(),
            origin="upload",
            title=name,
            lang=lang or None,
            level=level or None,
            direction=direction or None,
        )
    except CvError as exc:
        raise http_error(exc) from exc
    except ApplicationError as exc:  # format, size
        raise HTTPException(exc.status, str(exc)) from exc
    return await _file_out(session, item)


@router.get("/files/{file_id}", response_model=CvFileOut)
async def get_file(session: SessionDep, file_id: int) -> CvFileOut:
    return await _file_out(session, await _lib(library.get_file(session, file_id)))


@router.patch("/files/{file_id}", response_model=CvFileOut)
async def patch_file(session: SessionDep, file_id: int, body: CvFilePatch) -> CvFileOut:
    fields = body.model_fields_set
    item = await _lib(
        library.update_file(
            session,
            file_id,
            name=body.name,
            note=body.note,
            **{k: getattr(body, k) or None for k in ("lang", "level", "direction") if k in fields},
        )
    )
    return await _file_out(session, item)


@router.delete("/files/{file_id}", status_code=204)
async def delete_file(
    session: SessionDep, resumes: ResumesDep, tasks: BackgroundTasks, file_id: int
) -> None:
    for path in await _lib(library.delete_file(session, file_id)):
        tasks.add_task(resumes.delete, path)


@router.get("/files/{file_id}/download")
async def download_file(
    session: SessionDep, resumes: ResumesDep, file_id: int, download: bool = True
) -> Response:
    item = await _lib(library.get_file(session, file_id))
    return _stored(resumes, item.path, item.content_type, item.filename, download)
