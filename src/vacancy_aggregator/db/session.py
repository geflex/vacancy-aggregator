"""Async engine and session factory."""

from functools import lru_cache
from typing import Any, cast

from sqlalchemy import CursorResult, Result
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from vacancy_aggregator.config import get_env


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(get_env().database_url, pool_pre_ping=True)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


def rowcount(result: Result[Any]) -> int:
    """Rows hit by an UPDATE/DELETE (`execute` types its `CursorResult` as `Result`)."""
    return cast(CursorResult[Any], result).rowcount or 0
