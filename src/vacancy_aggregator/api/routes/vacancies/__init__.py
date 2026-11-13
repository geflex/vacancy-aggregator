"""Feeds, vacancy cards, overrides, similar vacancies, groups, deletion (spec §5.3–§8)."""

from fastapi import APIRouter

from vacancy_aggregator.api.routes.vacancies import actions, card, create, feed, links
from vacancy_aggregator.api.routes.vacancies._common import _items, company_fields, sanitize_html
from vacancy_aggregator.api.routes.vacancies.feed import _matches

__all__ = ["_items", "_matches", "company_fields", "router", "sanitize_html"]

# The app matches routes in the order they are included: keep it.
router = APIRouter()
router.include_router(feed.router)
router.include_router(card.router)
router.include_router(create.router)
router.include_router(actions.router)
router.include_router(links.router)
