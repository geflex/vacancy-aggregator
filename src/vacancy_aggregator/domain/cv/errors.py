"""Errors and checks shared by the resume modules (spec 009 §4)."""

from typing import Any

from pydantic import ValidationError

from vacancy_aggregator.cv.model import Profile, clean


class CvError(Exception):
    """`status` is the HTTP status for the API; `errors` — validation details; `code` — a
    machine-readable reason the UI acts on (spec 033 §6.3)."""

    def __init__(
        self, status: int, message: str, errors: list[str] | None = None, code: str | None = None
    ) -> None:
        self.status = status
        self.errors = errors or []
        self.code = code
        super().__init__(message)


def _validation(what: str, exc: ValidationError) -> CvError:
    errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
    return CvError(422, f"{what}: ошибки валидации", errors)


def parse_profile(document: dict[str, Any]) -> Profile:
    try:
        return Profile.model_validate(document)
    except ValidationError as exc:
        raise _validation("профиль", exc) from exc


def clean_overrides(overrides: dict[str, Any]) -> dict[str, Any]:
    try:
        return clean(overrides)
    except ValidationError as exc:
        raise _validation("переопределения", exc) from exc
