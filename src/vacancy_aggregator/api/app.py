"""FastAPI application: JSON API under /api, the built frontend (if any) at /."""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.api.deps import get_resumes, get_store
from vacancy_aggregator.api.routes import (
    analyst,
    applications,
    chat,
    companies,
    cv,
    drafts,
    feed_review,
    interview,
    llm,
    llm_context,
    meta,
    notifications,
    places,
    positions,
    prompts,
    review,
    saved_filters,
    settings,
    skills,
    sources,
    specializations,
    stats,
    tasks,
    vacancies,
)
from vacancy_aggregator.chat.threads import stop_stale as stop_stale_chat
from vacancy_aggregator.companies.registry import sync_all as sync_companies
from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.config.logs import setup_logging
from vacancy_aggregator.cv.pdf import get_renderer
from vacancy_aggregator.db.backup import BackupError, StartupBackup
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.cv import (
    LevelsCheckFailed,
    drop_levels,
    legacy_categories,
    move_show_projects,
    upgrade_documents,
)
from vacancy_aggregator.domain.cv_library import backfill
from vacancy_aggregator.domain.errors import Conflict, DomainError, Invalid, NotFound
from vacancy_aggregator.domain.generations import stop_stale
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.stats import record_history
from vacancy_aggregator.feed_review import store as feed_review_store
from vacancy_aggregator.skills import get_skill_store
from vacancy_aggregator.tailor.store import stop_stale as stop_stale_adaptations

log = logging.getLogger(__name__)

FRONTEND_DIST = Path(__file__).parents[3] / "frontend" / "dist"

_STATUS: dict[type[DomainError], int] = {NotFound: 404, Conflict: 409, Invalid: 422}


async def startup_migrations(
    sessionmaker: async_sessionmaker[AsyncSession], backup: StartupBackup
) -> None:
    """Data migrations on start (spec 019 §2.2): each counts its changes in an open transaction
    and, if there are any, the database is backed up before the commit. A failed backup rolls
    the step back and stops the start (`BackupError` propagates); other errors are logged."""
    try:  # spec 010 §5: the variant's show_projects moved onto companies (before other steps)
        async with sessionmaker.begin() as session:
            moved_projects = await move_show_projects(session)
            if moved_projects:
                await backup.ensure()
        if moved_projects:
            log.info("moved show_projects of %d resume documents onto companies", moved_projects)
    except BackupError:
        raise
    except Exception:
        log.exception("could not move show_projects onto companies")
    try:  # spec 018 §4.1: documents written before the skill options
        async with sessionmaker.begin() as session:
            categories = legacy_categories(get_env().skills_path)
            upgraded = await upgrade_documents(session, categories)
            if upgraded:
                await backup.ensure()
        if upgraded:
            log.info("brought %d resume documents to the spec 018 format", upgraded)
    except BackupError:
        raise
    except Exception:
        log.exception("could not bring resume documents to the spec 018 format")
    try:  # spec 031 §5.3: resumes without levels, each as it was
        async with sessionmaker.begin() as session:
            dropped = await drop_levels(session, get_skill_store().load())
            if dropped:
                await backup.ensure()
        if dropped:
            log.info("brought %d resume documents to the spec 031 format (no levels)", dropped)
    except BackupError:
        raise
    except LevelsCheckFailed as exc:
        log.error("resume levels left as they were, resumes would change: %s", exc.problems)
    except Exception:
        log.exception("could not bring resume documents to the spec 031 format")
    try:  # spec 016 §3.4, §4.2: applications made before the library
        async with sessionmaker.begin() as session:
            moved = await backfill(session, get_resumes(), get_skill_store().load())
            if moved:
                await backup.ensure()
        if moved:
            log.info("moved %d applications into the resume library", moved)
    except BackupError:
        raise
    except Exception:
        log.exception("could not move applications into the resume library")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with get_sessionmaker().begin() as session:
        settings = get_store().settings
        await sync_sources(session, settings)
        await record_history(session, settings)  # spec 014 §2.1
        await stop_stale(session)  # spec 015: streams cut off by a restart
        await stop_stale_adaptations(session)  # spec 037: generations cut off by a restart
        await stop_stale_chat(session)  # spec 045: chat streams cut off by a restart
        await feed_review_store.mark_interrupted(session)  # spec 052: runs cut off by a restart
    env = get_env()
    backup = StartupBackup(env.database_url, env.data_dir, enabled=env.db_backup)
    await startup_migrations(get_sessionmaker(), backup)
    try:  # spec 021 §6: the registry is filled from the vacancies' companies
        async with get_sessionmaker().begin() as session:
            added, dropped = await sync_companies(session)
        if added or dropped:
            log.info("company registry: %d names added, %d companies dropped", added, dropped)
    except Exception:
        log.exception("could not sync the company registry")
    yield
    await get_renderer().close()


def create_app(
    *, frontend_dist: Path | None = FRONTEND_DIST, sync_on_start: bool = True
) -> FastAPI:
    # `va api --reload` starts the app in a child process that never runs the CLI callback:
    # the role comes through the environment (spec 044 §2.5). Tests and direct factory calls
    # have no role and write no files.
    if role := os.environ.get("VA_LOG_ROLE"):
        setup_logging(role)
    app = FastAPI(title="Vacancy aggregator", lifespan=lifespan if sync_on_start else None)
    routes = (
        vacancies,
        companies,
        positions,
        applications,
        cv,
        chat,
        drafts,
        feed_review,
        review,
        llm,
        prompts,
        analyst,
        interview,
        llm_context,
        sources,
        saved_filters,
        settings,
        notifications,
        skills,
        specializations,
        places,
        stats,
        tasks,
    )
    for module in (*routes, meta):
        app.include_router(module.router, prefix="/api")

    @app.exception_handler(DomainError)
    async def domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        """Domain errors as HTTP (spec 027 §3.1), in the shape of `HTTPException`."""
        status = next((code for kind, code in _STATUS.items() if isinstance(exc, kind)), 422)
        return JSONResponse({"detail": exc.detail}, status_code=status)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    if frontend_dist is not None and (frontend_dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")

        root = frontend_dist.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:  # sync: runs in the threadpool (file system access)
            if path == "api" or path.startswith("api/"):
                # An unknown API path is an error, not the app's page with 200.
                raise HTTPException(status_code=404, detail="Not Found")
            file = (root / path).resolve()
            if path and file.is_file() and file.is_relative_to(root):
                return FileResponse(file)
            return FileResponse(root / "index.html")

    return app
