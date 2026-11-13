"""Running the model's query (spec 025 §5 p.1, p.2, p.4).

Its own connection as the role `va_analyst`, a read-only transaction that is always rolled back,
`statement_timeout`, `search_path = analyst`, and no more than `row_limit` rows fetched.
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

type Connect = Callable[[], Awaitable[asyncpg.Connection]]


@dataclass(frozen=True)
class Result:
    columns: list[str]
    rows: list[list[Any]]  # JSON-ready values
    truncated: bool  # there were more rows than the limit

    def as_dict(self) -> dict[str, Any]:
        return {"columns": self.columns, "rows": self.rows, "truncated": self.truncated}


class ExecutionError(Exception):
    """The database refused the query; the message goes back to the model."""


def jsonable(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else str(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            return str(value)
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, list | tuple):
        return [jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    return str(value)


def _message(exc: asyncpg.PostgresError) -> str:
    parts = [str(exc).strip() or type(exc).__name__]
    for label, extra in (("DETAIL", exc.detail), ("HINT", exc.hint)):
        if extra:
            parts.append(f"{label}: {extra}")
    return "\n".join(parts)


class Sandbox:
    def __init__(self, connect: Connect, *, timeout: timedelta, row_limit: int) -> None:
        self._connect = connect
        self.timeout_ms = max(1, round(timeout.total_seconds() * 1000))
        self.row_limit = row_limit

    @asynccontextmanager
    async def _transaction(self, settings: dict[str, str]) -> AsyncIterator[asyncpg.Connection]:
        conn = await self._connect()
        try:
            await conn.set_type_codec(
                "jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog"
            )
            tr = conn.transaction(readonly=True)
            await tr.start()
            try:
                await conn.execute(f"SET LOCAL statement_timeout = {self.timeout_ms}")
                await conn.execute("SET LOCAL search_path = analyst")
                for name, value in settings.items():
                    await conn.execute("SELECT set_config($1, $2, true)", name, value)
                yield conn
            finally:
                await tr.rollback()
        finally:
            await conn.close()

    async def run(self, sql: str, settings: dict[str, str] | None = None) -> Result:
        """`settings` — transaction settings the analyst views read (spec 025 §3.1)."""
        try:
            async with self._transaction(settings or {}) as conn:
                return await self._fetch(conn, sql)
        except asyncpg.PostgresError as exc:
            raise ExecutionError(_message(exc)) from exc

    async def run_many(
        self,
        queries: list[str],
        settings: dict[str, str] | None = None,
        *,
        row_limit: int | None = None,
    ) -> list[Result]:
        """Several queries of the app's own (the schema description, lookups) in one
        connection; `row_limit` — instead of the sandbox's (dictionaries are longer)."""
        try:
            async with self._transaction(settings or {}) as conn:
                return [await self._fetch(conn, sql, row_limit) for sql in queries]
        except asyncpg.PostgresError as exc:
            raise ExecutionError(_message(exc)) from exc

    async def _fetch(
        self, conn: asyncpg.Connection, sql: str, row_limit: int | None = None
    ) -> Result:
        limit = row_limit or self.row_limit
        stmt = await conn.prepare(sql)
        columns = [a.name for a in stmt.get_attributes()]
        cursor = await stmt.cursor()
        records = await cursor.fetch(limit + 1)
        rows = [[jsonable(v) for v in r.values()] for r in records[:limit]]
        return Result(columns=columns, rows=rows, truncated=len(records) > limit)
