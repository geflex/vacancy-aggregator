"""The resume profile and the user's skills (spec 009 §11)."""

from datetime import date

from fastapi import APIRouter

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep
from vacancy_aggregator.api.routes.cv._common import _profile_out, http_error
from vacancy_aggregator.api.schemas import (
    CvDirectionChange,
    CvProfileIn,
    CvProfileOut,
)
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.skills import MySkill, my_skills
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain.cv import CvError, directions
from vacancy_aggregator.domain.cv.directions import DirectionChange

router = APIRouter(prefix="/cv", tags=["cv"])


# --- profile -------------------------------------------------------------------------------------


@router.get("/profile", response_model=CvProfileOut)
async def get_profile(session: SessionDep) -> CvProfileOut:
    return _profile_out(await domain.get_profile(session))


@router.put("/profile", response_model=CvProfileOut)
async def save_profile(session: SessionDep, body: CvProfileIn) -> CvProfileOut:
    try:
        return _profile_out(await domain.save_profile(session, body.document, body.version))
    except CvError as exc:
        raise http_error(exc) from exc


async def _direction_change(
    session: SessionDep, change: DirectionChange, dry_run: bool
) -> CvDirectionChange:
    profile = None if dry_run else _profile_out(await domain.get_profile(session))
    return CvDirectionChange(rewritten=change.rewritten, changed=change.changed, profile=profile)


@router.post("/profile/directions/{direction_id}/base", response_model=CvDirectionChange)
async def make_base_direction(
    session: SessionDep,
    store: SkillStoreDep,
    direction_id: str,
    dry_run: bool = False,
    version: int | None = None,
) -> CvDirectionChange:
    """«Сделать основным» (spec 031 §3.4); `dry_run` — only what it would do."""
    try:
        change = await directions.make_base_direction(
            session, store.load(), direction_id, dry_run=dry_run, version=version
        )
    except CvError as exc:
        raise http_error(exc) from exc
    return await _direction_change(session, change, dry_run)


@router.delete("/profile/directions/{direction_id}", response_model=CvDirectionChange)
async def delete_direction(
    session: SessionDep,
    store: SkillStoreDep,
    direction_id: str,
    dry_run: bool = False,
    version: int | None = None,
) -> CvDirectionChange:
    """Spec 031 §3.6; `dry_run` — only what it would do."""
    try:
        change = await directions.delete_direction(
            session, store.load(), direction_id, dry_run=dry_run, version=version
        )
    except CvError as exc:
        raise http_error(exc) from exc
    return await _direction_change(session, change, dry_run)


@router.get("/skills", response_model=list[MySkill])
async def get_my_skills(session: SessionDep) -> list[MySkill]:
    """My skills with experience, from the profile (spec 009 §8; for B39)."""
    profile = Profile.model_validate((await domain.get_profile(session)).document)
    return my_skills(profile, date.today())
