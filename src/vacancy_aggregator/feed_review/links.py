"""Platform and LinkedIn rules of the feed review (spec 052 §3.7, §3.8). Pure functions."""

import re
from typing import Any
from urllib.parse import urlparse

from vacancy_aggregator.config.models import FeedReviewSettings

_LINKEDIN = re.compile(r"(?:^|//|\.)linkedin\.com(?:/|$)", re.IGNORECASE)
_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_HH = re.compile(r"(?:^|//|\.)hh\.(?:ru|kz|uz|by|kg|tj|am|ge)(?:/|$)", re.IGNORECASE)
_TG_LINK_KEYS = ("links", "url", "urls")


def _host(url: str) -> str:
    try:
        return urlparse(url).hostname or ""
    except ValueError:
        return ""


def is_linkedin(url: str | None, metadata: dict[str, Any] | None, description: str | None) -> bool:
    """A LinkedIn link in the vacancy's URL, its Telegram links or its text (spec §3.8)."""
    if url and (_LINKEDIN.search(_host(url)) or _LINKEDIN.search(url)):
        return True
    meta = metadata or {}
    tg = meta.get("tg")
    if isinstance(tg, dict):
        for key in _TG_LINK_KEYS:
            value = tg.get(key)
            values = value if isinstance(value, list) else [value]
            for item in values:
                if isinstance(item, str) and _LINKEDIN.search(item):
                    return True
    return any(_LINKEDIN.search(found) for found in _URL.findall(description or ""))


def is_hh(url: str | None, platform: str | None) -> bool:
    return platform == "hh" or bool(url and _HH.search(_host(url)))


def platform_of(url: str | None) -> str | None:
    """The platform a link leads to, for the target rule and the feed (spec §3.7)."""
    if not url:
        return None
    host = _host(url).lower()
    if _HH.search(host):
        return "hh"
    if _LINKEDIN.search(host):
        return "linkedin"
    return None


def tailor_allowed(platform: str | None, settings: FeedReviewSettings) -> bool:
    return platform not in set(settings.no_tailor_platforms)
