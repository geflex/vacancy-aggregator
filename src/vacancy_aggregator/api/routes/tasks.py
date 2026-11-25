"""The sidebar's background work (spec 049): runs and other tasks."""

from fastapi import APIRouter

from vacancy_aggregator.api.deps import SessionDep, SettingsDep
from vacancy_aggregator.api.schemas import ActiveTaskGroup, ActiveTasks
from vacancy_aggregator.domain.tasks import active_tasks

router = APIRouter(tags=["tasks"])


@router.get("/tasks/active", response_model=ActiveTasks)
async def active(session: SessionDep, settings: SettingsDep) -> ActiveTasks:
    """Both indicators: runs, and tasks that are not runs (spec 049 §4)."""
    found = await active_tasks(session, settings)
    return ActiveTasks(
        runs=ActiveTaskGroup(count=len(found.runs), items=found.runs),
        tasks=ActiveTaskGroup(count=len(found.tasks), items=found.tasks),
    )
