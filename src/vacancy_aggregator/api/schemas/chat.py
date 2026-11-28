"""The chat and the letter draft (specs 045 §9, 046 §5)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from vacancy_aggregator.chat.config import (
    ChatLimits,
    CommandKind,
    ContextBlock,
    FeedReviewSettings,
    LetterLang,
)


class ChatCommandIO(BaseModel):
    id: str
    name: str = ""
    description: str = ""
    kind: CommandKind
    prompt: str | None = None
    context: list[ContextBlock] = Field(default_factory=list)
    history: bool = True
    preset: str | None = None
    lang: LetterLang = "auto"
    # Spec 052 §6.1: a self-contained feed review command.
    provider: str | None = None
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)
    # Spec 052 §6.1: the run rules live in the command itself.
    review: FeedReviewSettings | None = None
    enabled: bool = True


class ChatCommandOut(ChatCommandIO):
    """A command as the chat page sees it: `unavailable` — why it cannot run right now."""

    unavailable: str | None = None


class ChatConfigOut(BaseModel):
    default_preset: str | None = None
    commands: list[ChatCommandOut]
    limits: ChatLimits
    errors: list[str]
    version: str
    default_prompt: str


class ChatConfigWrite(BaseModel):
    default_preset: str | None = None
    commands: list[ChatCommandIO] = Field(default_factory=list)
    limits: ChatLimits = Field(default_factory=ChatLimits)
    version: str | None = None


class ChatOut(BaseModel):
    id: int
    vacancy_id: int | None
    # The vacancy a general chat puts into its context (spec 051 §4); null for a chat of a vacancy.
    context_vacancy_id: int | None
    title: str
    # The chat's own vacancy title; null for a general chat (issue #211).
    vacancy_title: str | None = None
    cv_variant_id: int | None
    preset_id: str | None
    created_at: datetime
    updated_at: datetime
    message_count: int
    last_message: str | None
    # The time of the newest message; null while the chat is empty (issue #206).
    last_message_at: datetime | None = None


class ChatMessageOut(BaseModel):
    id: int
    parent_id: int | None
    role: Literal["user", "assistant", "note"]
    kind: Literal[
        "text",
        "clear",
        "help",
        "cover_letter",
        "tailor",
        "interview",
        "feed_review",
        "memory",
        "profile_extra",
    ]
    content: str
    command_id: str | None
    status: Literal["done", "running", "stopped", "error"]
    error: str | None
    preset_id: str | None
    provider_id: str | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    duration_ms: int | None
    created_at: datetime
    artifact: dict[str, Any] | None
    siblings: list[int]
    sibling_index: int
    sibling_count: int


class ChatMessageDetail(ChatMessageOut):
    params: dict[str, Any]
    system_prompt: str
    context: dict[str, Any]


class ChatDetail(ChatOut):
    context_vacancy_title: str | None = None
    messages: list[ChatMessageOut]


class ChatCreate(BaseModel):
    cv_variant_id: int | None = None
    preset_id: str | None = None
    context_vacancy_id: int | None = None


class ChatPatch(BaseModel):
    title: str | None = None
    cv_variant_id: int | None = None
    preset_id: str | None = None
    context_vacancy_id: int | None = None


class ChatSend(BaseModel):
    # Empty text is allowed after a command: the model gets «Выполни инструкцию» (spec §3.3 p.4).
    content: str = Field(default="", max_length=100000)
    # The command selected in the composer; the text may already start with `/id`.
    command: str | None = None
    preset_id: str | None = None
    # Only for editing a user message: the new version gets the original's parent.
    parent_id: int | None = None


class ChatRegenerate(BaseModel):
    message_id: int


class ChatActivate(BaseModel):
    message_id: int


class DraftOut(BaseModel):
    text: str
    lang: Literal["ru", "en"]
    cv_variant_id: int | None
    source: Literal["manual", "generation", "chat"]
    generation_id: int | None
    updated_at: datetime


class DraftWrite(BaseModel):
    text: str = Field(max_length=100000)
    lang: Literal["ru", "en"] | None = None
    cv_variant_id: int | None = None
    source: Literal["manual", "generation", "chat"] = "manual"
    generation_id: int | None = None


class DraftSaved(BaseModel):
    draft: DraftOut | None
    message: ChatMessageOut
