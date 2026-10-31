"""FastAPI application: JSON API under /api, the built frontend (if any) at /."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from vacancy_aggregator.api.deps import get_store
from vacancy_aggregator.api.routes import (
    applications,
    cv,
    meta,
    positions,
    settings,
    skills,
    sources,
    specializations,
    vacancies,
)
from vacancy_aggregator.cv.pdf import get_renderer
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.sources import sync_sources

FRONTEND_DIST = Path(__file__).parents[3] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with get_sessionmaker().begin() as session:
        await sync_sources(session, get_store().settings)
    yield
    await get_renderer().close()


def create_app(
    *, frontend_dist: Path | None = FRONTEND_DIST, sync_on_start: bool = True
) -> FastAPI:
    app = FastAPI(title="Vacancy aggregator", lifespan=lifespan if sync_on_start else None)
    routes = (vacancies, positions, applications, cv, sources, settings, skills, specializations)
    for module in (*routes, meta):
        app.include_router(module.router, prefix="/api")

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    if frontend_dist is not None and (frontend_dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")

        root = frontend_dist.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:  # sync: runs in the threadpool (file system access)
            file = (root / path).resolve()
            if path and file.is_file() and file.is_relative_to(root):
                return FileResponse(file)
            return FileResponse(root / "index.html")

    return app
