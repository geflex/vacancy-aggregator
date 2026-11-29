"""The prompt library (spec 050 §6)."""

from pydantic import BaseModel, ConfigDict, Field


class PromptIO(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    name: str = ""
    text: str
    requires: list[str] = Field(default_factory=list)
    # The command kinds/steps the prompt is meant for (spec 055 §6.1); empty — universal.
    for_: list[str] = Field(default_factory=list, alias="for")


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
