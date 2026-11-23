"""Session-level advisory locks of runs (spec 040 §5.1).

A live run holds the lock of its source (or of itself, for a one-vacancy run), so a run is
interrupted exactly when its lock is free. This keeps a concurrent `va fetch` from the CLI intact
and lets the periodic sweep tell a dead run from a live one.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class LockBusy(Exception):
    """Another process holds the run's lock."""


def source_key(source_id: str) -> ColumnElement[int]:
    """A run of the whole source (spec 001 §6)."""
    return func.hashtext(f"run:{source_id}")


def vacancy_key(run_id: int) -> ColumnElement[int]:
    """A run of one vacancy: refresh, add by link (spec 001 §8.3, 023)."""
    return func.hashtext(f"run-vacancy:{run_id}")


async def try_lock(session: AsyncSession, key: ColumnElement[int]) -> bool:
    """Take the lock on the session's connection; it stays until `unlock`."""
    return bool(await session.scalar(select(func.pg_try_advisory_lock(key))))


async def unlock(session: AsyncSession, key: ColumnElement[int]) -> None:
    await session.scalar(select(func.pg_advisory_unlock(key)))


@asynccontextmanager
async def hold(
    sessionmaker: async_sessionmaker[AsyncSession], key: ColumnElement[int]
) -> AsyncIterator[None]:
    """Hold the lock for the whole block on an autocommit connection; `LockBusy` if taken."""
    async with sessionmaker() as lock_session:
        conn = await lock_session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        locked = await conn.scalar(select(func.pg_try_advisory_lock(key)))
        if not locked:
            raise LockBusy()
        try:
            yield
        finally:
            await conn.scalar(select(func.pg_advisory_unlock(key)))
