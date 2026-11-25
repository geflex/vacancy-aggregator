"""The sidebar's background work: runs and other tasks (spec 049)."""

from pydantic import BaseModel


class TaskProgress(BaseModel):
    done: int
    total: int | None = None

    model_config = {"from_attributes": True}


class ActiveTask(BaseModel):
    kind: str  # run | notifications | dedup | metadata | cover_letter | analyst | chat | tailor
    title: str
    status: str  # running | queued
    detail: str | None = None
    progress: TaskProgress | None = None
    href: str | None = None

    model_config = {"from_attributes": True}


class ActiveTaskGroup(BaseModel):
    count: int
    items: list[ActiveTask]

    model_config = {"from_attributes": True}


class ActiveTasks(BaseModel):
    runs: ActiveTaskGroup
    tasks: ActiveTaskGroup
