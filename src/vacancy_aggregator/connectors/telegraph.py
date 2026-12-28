"""telegra.ph articles a post links to (spec 005 §3.1, B36).

Not a platform with a feed: an article is a page with the full text of a vacancy whose short
announcement is the post. It is loaded with one request to the public API (no browser), its node
tree is turned into the description html.
"""

import html as html_lib
import re
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import quote, unquote, urljoin, urlsplit

import httpx

from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
    StoredVacancy,
)
from vacancy_aggregator.connectors.htmltext import html_to_text
from vacancy_aggregator.vacancy import Inputs

BASE = "https://telegra.ph"
# The same service and API on two domains: a provider may block one of them (spec 005 §3.1).
API_HOSTS = ("https://api.telegra.ph", "https://api.graph.org")
GET_PAGE = "/getPage"
TIMEOUT = 20.0

_HOSTS = {"telegra.ph", "graph.org"}  # the same service on two domains
# An article path is its title and the date it was created: Senior-Python-Developer-10-23-4.
_PATH_RE = re.compile(r"/([^/]+-\d{2}-\d{2}(?:-\d+)?)/?")
# Tags an article has, kept as is; media (img, video, iframe, figure) are dropped.
_TAGS = {
    "a", "aside", "b", "blockquote", "br", "code", "em", "h3", "h4", "hr", "i", "li", "ol", "p",
    "pre", "s", "strong", "u", "ul",
}  # fmt: skip
_VOID = {"br", "hr"}


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(path, canonical URL) of a link to a telegra.ph article (spec 005 §3.1)."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").removeprefix("www.")
    m = _PATH_RE.fullmatch(parts.path)
    if parts.scheme not in ("http", "https") or host not in _HOSTS or not m:
        return None
    path = unquote(m.group(1))
    return path, f"{BASE}/{quote(path)}"


def nodes_to_html(nodes: list[Any]) -> str:
    """The article's node tree (`content` of the API) as html."""
    out: list[str] = []
    for node in nodes:
        if isinstance(node, str):
            out.append(html_lib.escape(node, quote=False))
            continue
        tag = node.get("tag")
        if tag not in _TAGS:
            continue
        if tag in _VOID:
            out.append(f"<{tag}>")
            continue
        attrs = ""
        href = (node.get("attrs") or {}).get("href")
        if tag == "a" and href:
            href = urljoin(f"{BASE}/", href)
            if href.startswith(("http://", "https://", "mailto:")):
                attrs = f' href="{html_lib.escape(href)}"'
        out.append(f"<{tag}{attrs}>{nodes_to_html(node.get('children') or [])}</{tag}>")
    return "".join(out)


class TelegraphInputs(Inputs):
    path: str
    data: Any


def parse_page(path: str, data: dict[str, Any]) -> NormalizedVacancy[TelegraphInputs] | None:
    """An API answer as the article's data; no such article -> None."""
    if not data.get("ok"):
        error = data.get("error") or "неизвестная ошибка"
        if error == "PAGE_NOT_FOUND":
            return None
        raise ConnectorError(f"telegra.ph: {error}")
    page = data["result"]
    html = nodes_to_html(page.get("content") or [])
    # The API names the domain the article is on: telegra.ph, or graph.org through the mirror.
    url = page.get("url") or f"{BASE}/{quote(path)}"
    return NormalizedVacancy(
        external_id=path,
        title=(page.get("title") or "").strip(),
        url=url,
        description_text=html_to_text(html),
        description_html=html,
    )


def from_inputs(inputs: TelegraphInputs) -> NormalizedVacancy[TelegraphInputs] | None:
    """The article from its input data (spec 028 §3.5): the API answer as it came."""
    item = parse_page(inputs["path"], inputs["data"])
    if item is not None:
        item.inputs = inputs
    return item


class TelegraphConnector(Connector):
    platform: ClassVar[str] = "telegraph"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.transport = transport

    async def fetch(self, ctx: RunContext):  # pragma: no cover - not a source
        raise ConnectorError("telegra.ph — не источник, только переход по ссылкам")
        yield

    async def fetch_one(
        self, ctx: RunContext, vacancy: StoredVacancy
    ) -> NormalizedVacancy[TelegraphInputs] | None:
        data, error = None, None
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=self.transport) as client:
            for host in API_HOSTS:
                url = f"{host}{GET_PAGE}/{quote(vacancy.external_id)}"
                response = None
                try:
                    response = await client.get(url, params={"return_content": "true"})
                    response.raise_for_status()
                    data = response.json()
                    break
                except (httpx.HTTPError, ValueError) as exc:
                    # A blocked or broken host: the same article is served by the mirror.
                    error = f"{urlsplit(host).hostname}: {exc or type(exc).__name__}"
        try:
            if data is None:
                raise ConnectorError(f"telegra.ph: {error}")
            return from_inputs(
                {
                    "parser": "telegraph",
                    "fetched_at": datetime.now(UTC).isoformat(),
                    "path": vacancy.external_id,
                    "data": data,
                }
            )
        except Exception as exc:
            if ctx.options.failure:
                await ctx.options.failure.capture(exc, url, response=response)
            raise
