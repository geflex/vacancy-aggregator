"""Streaming a request to a provider (spec 015 §4.2 p.5): server-sent events -> `Event`s."""

from collections.abc import AsyncIterator

import httpx

from vacancy_aggregator.llm.config import Protocol
from vacancy_aggregator.llm.protocols import Event, Failure, Request, error_message, parse_event

TIMEOUT = httpx.Timeout(connect=15.0, read=180.0, write=60.0, pool=15.0)


def make_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT)


async def stream(
    http: httpx.AsyncClient, protocol: Protocol, request: Request
) -> AsyncIterator[Event]:
    """Errors (HTTP, network, in-stream) come as a `Failure`, never as an exception."""
    try:
        async with http.stream(
            "POST", request.url, headers=request.headers, json=request.body
        ) as r:
            if r.status_code >= 400:
                yield Failure(error_message(r.status_code, await r.aread()))
                return
            data: list[str] = []
            async for line in r.aiter_lines():
                if line.startswith("data:"):
                    data.append(line[5:].lstrip())
                elif not line.strip() and data:
                    for event in parse_event(protocol, "\n".join(data)):
                        yield event
                    data = []
            if data:
                for event in parse_event(protocol, "\n".join(data)):
                    yield event
    except httpx.HTTPError as exc:
        yield Failure(f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__)
