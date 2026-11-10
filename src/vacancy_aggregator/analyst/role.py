"""The analyst's database role `va_analyst` (spec 025 §5 p.1).

Migration 0026 creates it without login; `va db upgrade` gives it the password from
`VA_ANALYST_DB_PASSWORD`. Without the variable the role is left alone: a branch stand on the same
server must not turn off the analyst of the main app.
"""

import asyncpg
from sqlalchemy.engine import make_url

ROLE = "va_analyst"


def analyst_dsn(database_url: str, password: str) -> str:
    """The app's database, connected to as the analyst (a plain asyncpg DSN)."""
    url = make_url(database_url).set(drivername="postgresql", username=ROLE, password=password)
    return url.render_as_string(hide_password=False)


def _admin_dsn(database_url: str) -> str:
    return make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)


async def set_password(database_url: str, password: str, role: str = ROLE) -> bool:
    """Let the role log in with this password; False if the role is not there yet."""
    conn = await asyncpg.connect(_admin_dsn(database_url))
    try:
        if not await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role):
            return False
        # utility statements take no parameters: the server quotes the name and the password
        sql = await conn.fetchval(
            "SELECT format('ALTER ROLE %I LOGIN PASSWORD %L', $1::text, $2::text)", role, password
        )
        await conn.execute(sql)
        return True
    finally:
        await conn.close()
