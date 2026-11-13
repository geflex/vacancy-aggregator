"""Errors of domain operations (spec 027 §3.1): the API turns them into HTTP responses
(`api/app.py`), the CLI and the worker report them as they are."""

from typing import Any


class DomainError(Exception):
    """`detail` is what the caller shows: a message or a structured payload."""

    def __init__(self, detail: Any) -> None:
        super().__init__(detail if isinstance(detail, str) else repr(detail))
        self.detail = detail


class NotFound(DomainError):
    """The requested object does not exist (HTTP 404)."""


class Conflict(DomainError):
    """The operation clashes with the current state (HTTP 409)."""


class Invalid(DomainError):
    """The input is not acceptable (HTTP 422)."""
