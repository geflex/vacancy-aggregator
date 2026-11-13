"""The graph's checkpointer (spec 026 §6): LangGraph's `AsyncPostgresSaver` in schema `langgraph`.

A session's graph waits for the answer in `interrupt()`; its state lives here between requests, so
a session goes on after a restart. The library's tables are unqualified, so the connection's
`search_path` puts them into schema `langgraph` (made by migration 0027). Their own migrations run
by `setup()` from `va db upgrade`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from sqlalchemy.engine import make_url

SCHEMA = "langgraph"


def conninfo(database_url: str) -> str:
    """The app's database as a libpq URI for psycopg (`DATABASE_URL` names the asyncpg driver)."""
    url = make_url(database_url).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


async def _connect(database_url: str) -> AsyncConnection[DictRow]:
    return await AsyncConnection.connect(
        conninfo(database_url),
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        options=f"-c search_path={SCHEMA}",
    )


@asynccontextmanager
async def saver(database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    """A checkpointer on its own connection, for one request."""
    conn = await _connect(database_url)
    try:
        yield AsyncPostgresSaver(conn)
    finally:
        await conn.close()


async def setup(database_url: str) -> bool:
    """Create or update the checkpointer's tables; idempotent. False — no schema yet (the
    database is below migration 0027)."""
    conn = await _connect(database_url)
    try:
        cur = await conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (SCHEMA,))
        if await cur.fetchone() is None:
            return False
        await AsyncPostgresSaver(conn).setup()
        return True
    finally:
        await conn.close()


def thread_id(session_id: int) -> str:
    return f"interview-{session_id}"
