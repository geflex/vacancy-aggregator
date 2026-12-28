"""A post with the data of the platform vacancy it links to (spec 005), as pure data.

The post stays in `raw.post`, the platform data and the attempts in `raw.follow`. The input data
(spec 028 §3.5) of such an item: `{"parser": "follow", "post": <post inputs>, "data": <platform
inputs> | null, "data_item": <stored platform data> | null, "target": {...}}` — the platform data
taken from `raw` (a re-read post) has no inputs of its own and is laid over the post as stored.
"""

import dataclasses
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from vacancy_aggregator.vacancy import NormalizedVacancy


@dataclass(frozen=True)
class Target:
    platform: str
    external_id: str
    url: str  # canonical link to the platform vacancy
    redirects: dict[str, str | None] = field(default_factory=dict, compare=False)

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.external_id}"


def dump(item: NormalizedVacancy) -> dict[str, Any]:
    """The item as JSON for `raw`, without its input data (kept apart, spec 028 §3.4)."""
    data = dataclasses.asdict(item)
    data.pop("inputs", None)
    if item.published_at is not None:
        data["published_at"] = item.published_at.isoformat()
    return data


def load(data: dict[str, Any]) -> NormalizedVacancy:
    fields = {f.name for f in dataclasses.fields(NormalizedVacancy)}
    item = NormalizedVacancy(**{k: v for k, v in data.items() if k in fields})
    if isinstance(item.published_at, str):
        item.published_at = datetime.fromisoformat(item.published_at)
    return item


def post_of(item: NormalizedVacancy) -> NormalizedVacancy:
    """The post itself, whether or not platform data was laid over it."""
    raw = item.raw or {}
    return load(raw["post"]) if "follow" in raw else item


def _follow(target: Target, attempts: int, error: str | None) -> dict[str, Any]:
    follow = {"target": target.key, "url": target.url, "attempts": attempts, "error": error}
    return follow | ({"redirects": target.redirects} if target.redirects else {})


def with_redirects(post: NormalizedVacancy, redirects: dict[str, str | None]) -> NormalizedVacancy:
    """The post without a target, its expanded redirects remembered for a re-read post (§3)."""
    follow = {"target": None, "redirects": redirects}
    return dataclasses.replace(post, raw={"post": dump(post), "follow": follow})


def apply_followed(
    post: NormalizedVacancy, data: NormalizedVacancy, target: Target
) -> NormalizedVacancy:
    """The platform data replaces the post's (§4); the post's link, date and `tg.*` stay."""
    own = {k: v for k, v in post.metadata.items() if k.startswith("tg.")}
    follow = _follow(target, 0, None)
    inputs: dict[str, Any] | None = None
    if post.inputs is not None:
        inputs = {
            "parser": "follow",
            "fetched_at": post.inputs["fetched_at"],
            "post": post.inputs,
            "data": data.inputs,
            "data_item": dump(data) if data.inputs is None else None,
            "target": dataclasses.asdict(target),
        }
    return dataclasses.replace(
        post,
        title=data.title or post.title,  # an article may have no title (§4)
        description_text=data.description_text,
        description_html=data.description_html,
        metadata={**data.metadata, **own},
        is_archived=data.is_archived,
        followed_url=target.url,
        raw={"post": dump(post), "follow": follow | {"data": dump(data)}},
        inputs=inputs,
    )


def not_followed(
    post: NormalizedVacancy, target: Target, attempts: int, error: str | None
) -> NormalizedVacancy:
    """The post's own data, with the failed attempt remembered for a retry."""
    follow = _follow(target, attempts, error)
    return dataclasses.replace(
        post, followed_url=None, raw={"post": dump(post), "follow": follow | {"data": None}}
    )
