"""The sidebar's background work (spec 049): runs and other tasks."""

from fastapi import APIRouter

from vacancy_aggregator.api.deps import (
    PlaceStoreDep,
    SessionDep,
    SettingsDep,
    SkillStoreDep,
    SpecializationStoreDep,
)
from vacancy_aggregator.api.schemas import ActiveTaskGroup, ActiveTasks
from vacancy_aggregator.domain.tasks import active_tasks
from vacancy_aggregator.domain.vacancies import extraction_version

router = APIRouter(tags=["tasks"])


@router.get("/tasks/active", response_model=ActiveTasks)
async def active(
    session: SessionDep,
    settings: SettingsDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
) -> ActiveTasks:
    """Both indicators: runs, and tasks that are not runs (spec 049 §4)."""
    version = extraction_version(skills.load(), specializations.load(), places.load())
    found = await active_tasks(session, settings, metadata_version=version)
    return ActiveTasks(
        runs=ActiveTaskGroup(count=len(found.runs), items=found.runs),
        tasks=ActiveTaskGroup(count=len(found.tasks), items=found.tasks),
    )
