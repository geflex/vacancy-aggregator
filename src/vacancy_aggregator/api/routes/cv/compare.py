"""Comparing two resumes (spec 032): the report, the edits and the ordered lists."""

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep
from vacancy_aggregator.api.routes.cv._common import http_error
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain.cv import CvError

router = APIRouter(prefix="/cv", tags=["cv"])


def _right(value: str | None) -> int | None:
    """`base` — the left variant's own base; otherwise a variant id (spec 032 §3.1)."""
    if value is None or value == "base":
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise HTTPException(422, "right — id варианта или base") from exc


@router.get("/compare", response_model=domain.CvCompare)
async def compare(
    session: SessionDep, store: SkillStoreDep, left: int, right: str | None = None
) -> domain.CvCompare:
    try:
        return await domain.compare(session, left, _right(right), store.load())
    except CvError as exc:
        raise http_error(exc) from exc
