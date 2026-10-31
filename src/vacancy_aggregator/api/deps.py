"""FastAPI dependencies. Tests override `get_store` and `get_session`."""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config import Settings, get_env
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.applications import ResumeStore
from vacancy_aggregator.skills import SkillStore, get_skill_store
from vacancy_aggregator.specializations import SpecializationStore, get_specialization_store


@lru_cache
def get_store() -> ConfigStore:
    return ConfigStore(get_env().config_path)


async def get_session() -> AsyncIterator[AsyncSession]:
    """One transaction per request, committed on success."""
    async with get_sessionmaker().begin() as session:
        yield session


def get_resumes() -> ResumeStore:
    return ResumeStore(get_env().data_dir)


def get_settings(store: Annotated[ConfigStore, Depends(get_store)]) -> Settings:
    return store.settings


SessionDep = Annotated[AsyncSession, Depends(get_session)]
StoreDep = Annotated[ConfigStore, Depends(get_store)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
ResumesDep = Annotated[ResumeStore, Depends(get_resumes)]
SkillStoreDep = Annotated[SkillStore, Depends(get_skill_store)]
SpecializationStoreDep = Annotated[SpecializationStore, Depends(get_specialization_store)]
