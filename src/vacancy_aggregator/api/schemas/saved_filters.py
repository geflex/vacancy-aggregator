"""Saved filter sets of the feed (spec 001 §8.2, B58)."""

from datetime import datetime

from pydantic import BaseModel, Field


class SavedFilterOut(BaseModel):
    """A saved filter set (spec §8.2, B58): `query` is the feed's URL query without the source."""

    model_config = {"from_attributes": True}

    id: int
    name: str
    query: str
    updated_at: datetime


class SavedFilterIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    query: str = Field(min_length=1, max_length=10_000)


class SavedFilterPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    query: str | None = Field(None, min_length=1, max_length=10_000)
