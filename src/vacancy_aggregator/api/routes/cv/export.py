"""Export and import of resumes (spec 009 §11)."""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, File, UploadFile

from vacancy_aggregator.api.deps import ResumesDep, SessionDep
from vacancy_aggregator.api.routes.cv._common import http_error
from vacancy_aggregator.api.routes.cv.variants import _file
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain import cv_library as library
from vacancy_aggregator.domain.cv import CvError

router = APIRouter(prefix="/cv", tags=["cv"])


# --- export --------------------------------------------------------------------------------------


@router.get("/export")
async def export(session: SessionDep, resumes: ResumesDep, files: bool = False) -> Any:
    """JSON, or with `files` a zip with the snapshots and files of the library (spec 016 §10)."""
    if not files:
        return await domain.export_all(session)
    name = f"cv-{date.today().isoformat()}.zip"
    content = await library.export_archive(session, resumes)
    return _file(content, "application/zip", name, download=True)


@router.post("/import", status_code=204)
async def import_(session: SessionDep, body: dict[str, Any]) -> None:
    try:
        await domain.import_all(session, body)
    except CvError as exc:
        raise http_error(exc) from exc


@router.post("/import-archive", status_code=204)
async def import_archive(
    session: SessionDep, resumes: ResumesDep, archive: Annotated[UploadFile, File()]
) -> None:
    try:
        await library.import_archive(session, resumes, await archive.read())
    except CvError as exc:
        raise http_error(exc) from exc
