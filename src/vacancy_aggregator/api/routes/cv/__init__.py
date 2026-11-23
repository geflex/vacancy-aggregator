"""Resumes: the profile, variants, preview, PDF and source, templates, skills, export
(spec 009 §11, spec 010 §8)."""

from fastapi import APIRouter

from vacancy_aggregator.api.routes.cv import (
    compare,
    documents,
    export,
    files,
    library,
    profile,
    tailor,
    templates,
    variants,
)
from vacancy_aggregator.api.routes.cv._common import http_error

__all__ = ["http_error", "router"]

# The app matches routes in the order they are included: keep it.
router = APIRouter()
router.include_router(profile.router)
router.include_router(variants.router)
router.include_router(templates.router)
router.include_router(export.router)
router.include_router(library.router)
router.include_router(compare.router)
router.include_router(files.router)
router.include_router(documents.router)
router.include_router(tailor.router)
