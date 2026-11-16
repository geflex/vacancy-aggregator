"""The resume profile and the user's skills (spec 009 §11)."""

from datetime import date

from fastapi import APIRouter

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep
from vacancy_aggregator.api.routes.cv._common import _profile_out, http_error
from vacancy_aggregator.api.schemas import (
    CvProfileIn,
    CvProfileOut,
)
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.skills import MySkill, my_skills
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain.cv import CvError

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


@router.get("/profile/usage", response_model=domain.ProfileUsage)
async def get_profile_usage(session: SessionDep, store: SkillStoreDep) -> domain.ProfileUsage:
    """Where achievements, wordings and positions are shown (spec 031 §8.1)."""
    return await domain.profile_usage(session, store.load())


@router.get("/skills", response_model=list[MySkill])
async def get_my_skills(session: SessionDep) -> list[MySkill]:
    """My skills with experience, from the profile (spec 009 §8; for B39)."""
    profile = Profile.model_validate((await domain.get_profile(session)).document)
    return my_skills(profile, date.today())
