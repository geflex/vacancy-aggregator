"""The hand fill of a vacancy's metadata (spec 047 §7)."""

from typing import Any

from pydantic import BaseModel, Field


class FillIn(BaseModel):
    """`command_id` — a command of the fill; None — the default one."""

    command_id: str | None = None


class FillFieldOut(BaseModel):
    """One proposal: «было → стало» with the current value's origin and the model's reason."""

    field: str
    before: Any = None
    before_origin: str | None = None
    after: Any = None
    reason: str = ""


class FillOut(BaseModel):
    fields: list[FillFieldOut]
    command_id: str
    provider_id: str
    model: str
    input_tokens: int
    output_tokens: int
    duration_ms: int
    warnings: list[str] = Field(default_factory=list)


class FillApply(BaseModel):
    """The confirmed values by field; anything else is not written."""

    values: dict[str, Any]


class FillAppliedOut(BaseModel):
    applied: list[str]
    skipped_manual: list[str]
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Any]
    metadata_origin: dict[str, Any]
    filled_previous: dict[str, Any]


class FillResetOut(BaseModel):
    field: str
    metadata: dict[str, Any]
    metadata_origin: dict[str, Any]
    filled_previous: dict[str, Any]
