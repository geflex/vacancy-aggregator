"""FastAPI dependencies. Tests override `get_store` and `get_session`."""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

import httpx
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.chat.store import ChatConfigStore, get_chat_store
from vacancy_aggregator.config import Settings, get_env
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.applications import ResumeStore
from vacancy_aggregator.llm.client import make_http
from vacancy_aggregator.llm.secrets import SecretStore, get_secret_store
from vacancy_aggregator.llm.store import LlmStore, get_llm_store
from vacancy_aggregator.places import PlaceStore, get_place_store
from vacancy_aggregator.prompts.store import PromptStore, get_prompt_store
from vacancy_aggregator.skills import SkillStore, get_skill_store
from vacancy_aggregator.specializations import SpecializationStore, get_specialization_store


@lru_cache
def get_store() -> ConfigStore:
    return ConfigStore(get_env().config_path)


async def get_session() -> AsyncIterator[AsyncSession]:
    """One transaction per request, committed on success."""
    async with get_sessionmaker().begin() as session:
        yield session


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """For work that outlives the request's transaction (a streamed generation, spec 015)."""
    return get_sessionmaker()


@lru_cache
def get_llm_http() -> httpx.AsyncClient:
    return make_http()


def get_resumes() -> ResumeStore:
    return ResumeStore(get_env().data_dir)


def get_settings(store: Annotated[ConfigStore, Depends(get_store)]) -> Settings:
    return store.settings


# Session types for route helpers: routes import nothing from sqlalchemy (spec 027 §3.1).
Session = AsyncSession
SessionFactory = async_sessionmaker[AsyncSession]

SessionDep = Annotated[AsyncSession, Depends(get_session)]
StoreDep = Annotated[ConfigStore, Depends(get_store)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
ResumesDep = Annotated[ResumeStore, Depends(get_resumes)]
SkillStoreDep = Annotated[SkillStore, Depends(get_skill_store)]
SpecializationStoreDep = Annotated[SpecializationStore, Depends(get_specialization_store)]
PlaceStoreDep = Annotated[PlaceStore, Depends(get_place_store)]
LlmStoreDep = Annotated[LlmStore, Depends(get_llm_store)]
ChatStoreDep = Annotated[ChatConfigStore, Depends(get_chat_store)]
PromptStoreDep = Annotated[PromptStore, Depends(get_prompt_store)]
SecretStoreDep = Annotated[SecretStore, Depends(get_secret_store)]
LlmHttpDep = Annotated[httpx.AsyncClient, Depends(get_llm_http)]
SessionFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]
