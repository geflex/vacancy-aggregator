import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

import position_check
import pytest
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

# No backups before migrations in tests (spec 019 §3); tests of backups turn them on themselves.
os.environ.setdefault("VA_DB_BACKUP", "0")
# Fake runs must never rotate the operator's snapshots. Tests opt in under tmp_path.
os.environ["VA_SAVE_FAILURES"] = "false"

POSTGRES_IMAGE = "postgres:17-alpine"

# Positions stay in step with their vacancies (spec 027 §2.3): checked on every commit.
position_check.install()


def _migrate(url: str) -> None:
    from alembic import command

    from vacancy_aggregator.cli import alembic_config

    cfg = alembic_config()
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    from vacancy_aggregator.interview.checkpoint import setup

    asyncio.run(setup(url))  # as `va db upgrade` does (spec 026 §6)


@contextmanager
def _temporary_database(server_url: str) -> Iterator[str]:
    """A throwaway database on an existing server (`VA_TEST_DATABASE_URL`), dropped afterwards."""
    import asyncpg
    from sqlalchemy.engine import make_url

    server = make_url(server_url)
    name = f"va_test_{uuid.uuid4().hex[:12]}"
    admin_dsn = server.set(drivername="postgresql").render_as_string(hide_password=False)

    async def admin(sql: str) -> None:
        conn = await asyncpg.connect(admin_dsn)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    asyncio.run(admin(f'CREATE DATABASE "{name}"'))
    try:
        yield server.set(database=name).render_as_string(hide_password=False)
    finally:
        asyncio.run(admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Fresh Postgres with all migrations applied.

    By default a container (testcontainers). With `VA_TEST_DATABASE_URL` (e.g. the dev Postgres,
    `postgresql+asyncpg://va:va@127.0.0.1:5434/postgres`) a temporary database on that server.
    """
    if server_url := os.environ.get("VA_TEST_DATABASE_URL"):
        with _temporary_database(server_url) as url:
            _migrate(url)
            yield url
        return
    testcontainers = pytest.importorskip("testcontainers.postgres")
    try:
        container = testcontainers.PostgresContainer(POSTGRES_IMAGE, driver="asyncpg")
        container.start()
    except Exception as exc:  # Docker is not running
        pytest.skip(f"Docker is not available: {exc}")
    try:
        url = container.get_connection_url()
        _migrate(url)
        yield url
    finally:
        container.stop()


@pytest.fixture
def temporary_database(database_url: str):
    """Factory of extra empty databases on the test server (for migration tests)."""
    return lambda: _temporary_database(database_url)


@pytest.fixture(scope="session")
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Session inside a transaction that is rolled back after the test."""
    async with engine.connect() as conn:
        trans = await conn.begin()
        maker = async_sessionmaker(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        async with maker() as session:
            yield session
            if session.is_active and not session.in_nested_transaction():
                await session.run_sync(position_check.verify)
        await trans.rollback()


@pytest.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Committed-transactions sessionmaker over a clean database (for code that commits itself)."""
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE sources, vacancies, vacancy_groups, exclusions, runs, feed_views,"
                " dedup_state, cv_profile, cv_variants, cv_snapshots, cv_files,"
                " cv_profile_versions, setting_history, companies, saved_filters, analyst_runs,"
                " interview_sessions, interview_topics, run_vacancies, notification_digest_state,"
                " chat_threads, cover_letter_drafts, user_llm_context"
                " RESTART IDENTITY CASCADE"
            )
        )
    yield async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def _pdf_cache(tmp_path, monkeypatch) -> None:
    """Built PDFs go to the test's own directory, not `data/cv-cache` (spec 011 §2)."""
    from vacancy_aggregator.cv import cache

    monkeypatch.setattr(cache, "_cache", cache.PdfCache(tmp_path / "cv-cache"))
