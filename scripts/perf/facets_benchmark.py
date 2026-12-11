"""Historical script"""

import asyncio
import logging
import time
from contextlib import asynccontextmanager

from sqlalchemy import event

from vacancy_aggregator.api.deps import get_session
from vacancy_aggregator.db.session import get_engine
from vacancy_aggregator.domain.facets import facets

engine = get_engine()


plan_log = logging.getLogger("db.explain")


@event.listens_for(engine.sync_engine, "after_cursor_execute")
def _log_explain(conn, cursor, statement, parameters, context, executemany):
    if not statement.lstrip().upper().startswith(("SELECT", "WITH")):
        return

    # print(statement)
    # return

    try:
        # отдельный DBAPI-курсор на том же соединении.
        # asyncpg уже вычитал строки в буфер, так что исходный cursor
        # не испортится.
        raw = conn.connection.dbapi_connection
        ex_cur = raw.cursor()
        try:
            ex_cur.execute(
                f"EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) {statement}",
                parameters,
            )
            plan = "\n".join(row[0] for row in ex_cur.fetchall())
        finally:
            ex_cur.close()
    except Exception:
        plan_log.exception("EXPLAIN failed: %s", statement)
        return

    plan_log.info(
        "SQL:\n%s\nPARAMS: %r\nPLAN:\n%s",
        statement,
        parameters,
        plan,
    )


@asynccontextmanager
async def async_session_factory():
    agen = get_session()
    session = await anext(agen)
    try:
        yield session
    finally:
        await agen.aclose()


async def facets_bench():
    async with async_session_factory() as session:
        t = time.time()
        await facets(session)
        print("time:", time.time() - t)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(facets_bench())
