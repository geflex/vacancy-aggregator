"""A vacancy as a connector returns it, before it is stored (plan §4.1): shared by the
connectors that make it and the domain that stores it."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from typing_extensions import TypedDict


class CardHtmlInput(TypedDict):
    html: str


class CardFieldsInput(TypedDict):
    fields: dict[str, Any]


class Inputs(TypedDict):
    parser: str
    fetched_at: str


class WebInputs(Inputs):
    external_id: str
    detail: str
    card: CardHtmlInput | CardFieldsInput | None


@dataclass
class NormalizedVacancy[I: Inputs = Inputs]:
    external_id: str
    title: str
    url: str | None = None
    description_text: str | None = None
    description_html: str | None = None
    published_at: datetime | None = None
    # Normalized fields (fields) plus flat platform extras like `hh.address`.
    metadata: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] | None = None
    is_archived: bool = False
    # Spec 005: the platform vacancy the data was taken from (a link in a post).
    followed_url: str | None = None
    # Spec 028 §3.5: what the data was parsed from, to parse it again with newer code (JSON).
    inputs: Inputs | WebInputs | dict[str, Any] | None = None
    error: str | None = None
    partially_fetched: bool = False
