"""The prompt library (spec 050 §6)."""

from pydantic import BaseModel, Field


class PromptIO(BaseModel):
    id: str
    name: str = ""
    text: str
    requires: list[str] = Field(default_factory=list)


class PromptOut(PromptIO):
    builtin: bool = False
    used_in: list[str] = Field(default_factory=list)


class PromptConfigOut(BaseModel):
    prompts: list[PromptOut]
    errors: list[str] = Field(default_factory=list)
    version: str


class PromptConfigWrite(BaseModel):
    prompts: list[PromptIO] = Field(default_factory=list)
    version: str | None = None
