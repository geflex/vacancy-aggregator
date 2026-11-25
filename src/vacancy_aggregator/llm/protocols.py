"""Request bodies and stream events of the two protocols (spec 015 §2.1, §2.3). Pure.

`params` go into the body as is; a `null` value means "do not send" (e.g. `stream_options:
null` for a provider that rejects it). The app sets only the model, the messages and `stream`.
"""

import base64
import json
from dataclasses import dataclass, field
from typing import Any

from vacancy_aggregator.llm.config import Protocol, Provider

ANTHROPIC_URL = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_MAX_TOKENS = 1024  # required by the Messages API (spec §2.3 p.3)


@dataclass(frozen=True)
class PdfFile:
    name: str
    content: bytes

    @property
    def base64(self) -> str:
        return base64.b64encode(self.content).decode()


@dataclass(frozen=True)
class Request:
    url: str
    headers: dict[str, str] = field(repr=False)  # holds the key
    body: dict[str, Any]

    def sent_params(self) -> dict[str, Any]:
        """What went into the body besides the messages — for the history (spec §5.1)."""
        return {k: v for k, v in self.body.items() if k not in ("messages", "system")}


def _merge(body: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    for k, v in params.items():
        if v is None:
            body.pop(k, None)
        else:
            body[k] = v
    return body


def build_request(
    provider: Provider,
    api_key: str,
    model: str,
    params: dict[str, Any],
    system: str,
    user: str,
    pdf: PdfFile | None = None,
    messages: list[tuple[str, str]] | None = None,
) -> Request:
    """`messages` — a multi-turn request (spec 045 §5.2); `user` is the single-turn shortcut."""
    if provider.protocol == "anthropic":
        if messages is not None:
            body: dict[str, Any] = {"model": model, "max_tokens": ANTHROPIC_MAX_TOKENS}
            _merge(body, params)
            if system.strip():
                body["system"] = system
            body["messages"] = [
                {"role": role, "content": [{"type": "text", "text": text}]}
                for role, text in messages
            ]
            body["stream"] = True
            base = (provider.base_url or ANTHROPIC_URL).rstrip("/")
            url = base if base.endswith("/messages") else f"{base}/v1/messages"
            headers = {
                "x-api-key": api_key,
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            }
            return Request(url=url, headers=headers, body=body)
        content: list[dict[str, Any]] = []
        if pdf is not None:
            content.append(
                {
                    "type": "document",
                    "source": {
                        "type": "base64",
                        "media_type": "application/pdf",
                        "data": pdf.base64,
                    },
                    "title": pdf.name,
                }
            )
        content.append({"type": "text", "text": user})
        body = {"model": model, "max_tokens": ANTHROPIC_MAX_TOKENS}
        _merge(body, params)
        if system.strip():
            body["system"] = system
        body["messages"] = [{"role": "user", "content": content}]
        body["stream"] = True
        base = (provider.base_url or ANTHROPIC_URL).rstrip("/")
        url = base if base.endswith("/messages") else f"{base}/v1/messages"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        return Request(url=url, headers=headers, body=body)

    if messages is not None:
        turns: list[dict[str, Any]] = []
        if system.strip():
            turns.append({"role": "system", "content": system})
        turns.extend({"role": role, "content": text} for role, text in messages)
        body = {"model": model, "stream_options": {"include_usage": True}}
        _merge(body, params)
        body["messages"] = turns
        body["stream"] = True
        url = f"{(provider.base_url or '').rstrip('/')}/chat/completions"
        headers = {"authorization": f"Bearer {api_key}", "content-type": "application/json"}
        return Request(url=url, headers=headers, body=body)

    user_content: str | list[dict[str, Any]] = user
    if pdf is not None:
        user_content = [
            {
                "type": "file",
                "file": {
                    "filename": pdf.name,
                    "file_data": f"data:application/pdf;base64,{pdf.base64}",
                },
            },
            {"type": "text", "text": user},
        ]
    payload: list[dict[str, Any]] = []
    if system.strip():
        payload.append({"role": "system", "content": system})
    payload.append({"role": "user", "content": user_content})
    body = {"model": model, "stream_options": {"include_usage": True}}
    _merge(body, params)
    body["messages"] = payload
    body["stream"] = True
    url = f"{(provider.base_url or '').rstrip('/')}/chat/completions"
    headers = {"authorization": f"Bearer {api_key}", "content-type": "application/json"}
    return Request(url=url, headers=headers, body=body)


# --- stream events -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Delta:
    text: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class Failure:
    message: str


type Event = Delta | Usage | Failure


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def parse_event(protocol: Protocol, data: str) -> list[Event]:
    """One SSE `data:` payload -> the events in it (none for the bookkeeping ones)."""
    if not data or data == "[DONE]":
        return []
    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, dict):
        return []
    if protocol == "anthropic":
        kind = payload.get("type")
        if kind == "content_block_delta":
            delta = payload.get("delta") or {}
            if delta.get("type") == "text_delta" and delta.get("text"):
                return [Delta(delta["text"])]
        elif kind == "message_start":
            usage = (payload.get("message") or {}).get("usage") or {}
            tokens = [
                _int(usage.get(k))
                for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
            ]
            if any(t is not None for t in tokens):
                return [Usage(input_tokens=sum(t or 0 for t in tokens))]
        elif kind == "message_delta":
            usage = payload.get("usage") or {}
            if (out := _int(usage.get("output_tokens"))) is not None:
                return [Usage(output_tokens=out)]
        elif kind == "error":
            error = payload.get("error") or {}
            return [Failure(str(error.get("message") or error or "ошибка провайдера"))]
        return []
    if payload.get("error"):
        error = payload["error"]
        message = error.get("message") if isinstance(error, dict) else str(error)
        return [Failure(str(message or "ошибка провайдера"))]
    events: list[Event] = []
    for choice in payload.get("choices") or []:
        content = (choice.get("delta") or {}).get("content")
        if isinstance(content, str) and content:
            events.append(Delta(content))
    usage = payload.get("usage")
    if isinstance(usage, dict):
        events.append(
            Usage(
                input_tokens=_int(usage.get("prompt_tokens")),
                output_tokens=_int(usage.get("completion_tokens")),
            )
        )
    return events


def error_message(status: int, body: bytes) -> str:
    """The provider's error text from a non-2xx response."""
    text = body.decode("utf-8", "replace").strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    message = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message")
        elif isinstance(error, str):
            message = error
        message = message or payload.get("message") or payload.get("detail")
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        message = (payload[0].get("error") or {}).get("message")
    return f"HTTP {status}: {message or text[:500] or 'нет текста ошибки'}"
