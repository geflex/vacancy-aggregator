"""The model's reply for filling vacancy metadata (spec 047 §4.1).

The reply is a flat tool call: every metadata field is optional, values are strings and lists of
strings rather than strict enums — the model may answer «B1+», «Remote», «3 года», and the
canonical values are checked after parsing (`metadata.material.normalize`). Unknown fields
(`language`, `tags`, `place`, `title`…) are ignored by Pydantic.
"""

from typing import Any

from pydantic import BaseModel, Field, model_validator

from vacancy_aggregator.fields import FIELDS

# The reply's fields: every metadata field but the detected `language`/`tags`, the derived
# `place` and the card's own overridable fields (spec 047 §4.1).
SCHEMA_FIELDS: tuple[str, ...] = tuple(
    name
    for name in FIELDS
    if name not in {"language", "tags", "place", "title", "description_text"}
)

type Scalars = str | int | float | bool


class RawSkill(BaseModel):
    """A skill as the model returns it: `min_years` and `optional` — only when the text says so."""

    name: str
    min_years: Scalars | None = None
    optional: Scalars | None = None


class MetadataFillReply(BaseModel):
    """The tool call's payload; the function's name in the prompt is `MetadataFillReply`."""

    company: str | None = None
    location: list[str] | str | None = None
    work_format: list[str] | str | None = None
    remote_country: list[str] | str | None = None
    employment: str | None = None
    experience_min: Scalars | None = None
    salary_from: Scalars | None = None
    salary_to: Scalars | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    salary_gross: bool | str | None = None
    seniority: str | None = None
    english_level: str | None = None
    specialization: list[str] | str | None = None
    skills: list[RawSkill] | None = None
    contacts: list[str] | str | None = None
    # A short sentence per proposed field for the diff (spec 047 §3.2).
    reasons: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _clean_reasons(self) -> "MetadataFillReply":
        self.reasons = {
            name: text.strip()
            for name, text in self.reasons.items()
            if name in SCHEMA_FIELDS and isinstance(text, str) and text.strip()
        }
        return self

    def provided(self) -> dict[str, Any]:
        """The fields the model actually filled: no empty strings, lists or nulls."""
        out: dict[str, Any] = {}
        for name in SCHEMA_FIELDS:
            value = getattr(self, name)
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            if isinstance(value, list) and not value:
                continue
            out[name] = value
        return out
