"""Input data of a web platform vacancy (spec 028 §3.5): what its data is parsed from.

`{"parser": <platform>, "external_id", "fetched_at": iso, "detail": <vacancy page HTML>,
"card": <card> | null}`, the card being `{"html": ...}` (the card's node from the search page)
or `{"fields": ...}` (a card `fetch_one` made of the stored vacancy). Parsing it again needs no
browser: the connectors parse ready HTML with pure functions.
"""

import dataclasses
import types
import typing
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from selectolax.lexbor import LexborHTMLParser

from vacancy_aggregator.vacancy import CardFieldsInput, CardHtmlInput, NormalizedVacancy, WebInputs


class _Card(Protocol):
    @property
    def external_id(self) -> str: ...


# What a page needs only to be shown: inline styles alone are ~1.5 MB of an hh page (§3.5).
_PRESENTATION = ("style", "svg", "noscript", "link", "iframe", "template")


def slim_html(html: str) -> str:
    """The page without styles, icons and code: ~10 times less to store. Script data that
    parsers read (JSON-LD, `__NEXT_DATA__`: any `type` with `json`) stays."""
    tree = LexborHTMLParser(html)
    for tag in _PRESENTATION:
        for node in tree.css(tag):
            node.decompose()
    for node in tree.css("script"):
        if "json" not in (node.attributes.get("type") or "").lower():
            node.decompose()
    return tree.html or ""


def _is_datetime(annotation: Any) -> bool:
    args = typing.get_args(annotation) if isinstance(annotation, types.UnionType) else ()
    return annotation is datetime or datetime in args


def card_input(card: Any) -> CardHtmlInput | CardFieldsInput:
    """The card as input data: its HTML if it came from a search page, else its fields."""
    html = getattr(card, "html", "")
    if html:
        return {"html": slim_html(html)}
    fields: dict[str, Any] = {}
    for f in dataclasses.fields(card):
        if f.name == "html":
            continue
        value = getattr(card, f.name)
        fields[f.name] = value.isoformat() if isinstance(value, datetime) else value
    return {"fields": fields}


def card_from_input[C: _Card](
    card_type: type[C], inputs: WebInputs, parse: Callable[[str], list[C]]
) -> C | None:
    """The card back: parsed from its HTML (by the connector's own `parse_cards`) or rebuilt."""
    data, external_id = inputs["card"], inputs["external_id"]
    if data is None:
        return None
    if "html" in data:
        return next((c for c in parse(data["html"]) if c.external_id == external_id), None)  # type: ignore[typeddict-item]
    hints = typing.get_type_hints(card_type)
    fields = dict(data["fields"])
    for name, value in fields.items():
        if isinstance(value, str) and _is_datetime(hints.get(name)):
            fields[name] = datetime.fromisoformat(value)
    return card_type(**fields)


def web_inputs(
    platform: str,
    external_id: str,
    detail: str,
    card: Any = None,
    fetched_at: datetime | None = None,
) -> WebInputs:
    """`card`: only where the vacancy takes data from it (a title, a link, a date). The pages
    are kept slim: the item is parsed from these very data, so a run and a re-parse agree."""
    return {
        "parser": platform,
        "external_id": external_id,
        "fetched_at": (datetime.now(UTC) if fetched_at is None else fetched_at).isoformat(),
        "detail": slim_html(detail),
        "card": card_input(card) if card is not None else None,
    }


def fetched_at(inputs: WebInputs) -> datetime:
    return datetime.fromisoformat(inputs["fetched_at"])


def with_inputs(item: NormalizedVacancy, inputs: WebInputs) -> NormalizedVacancy:
    item.inputs = inputs
    return item
