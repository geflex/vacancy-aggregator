"""The library in use: built-in prompts plus the ones from `config/prompts.yaml` (spec 050 §3).

Presets and commands keep ids; resolving a text, checking a reference and checking the required
mentions all go through this module.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from vacancy_aggregator.prompts.builtin import (
    STEP_BUILTINS,
    STEP_MENTIONS,
    BuiltinPrompt,
    all_builtins,
    builtin,
    builtin_text,
)
from vacancy_aggregator.prompts.model import Prompt, missing_mentions, normalized

type PromptLike = Prompt | BuiltinPrompt


class PromptMissing(Exception):
    """A config refers to a prompt that is not in the library."""

    def __init__(self, prompt_id: str) -> None:
        self.prompt_id = prompt_id
        super().__init__(f"нет промпта {prompt_id!r}")


class Use(NamedTuple):
    """Where a prompt is chosen; `label` is what the settings table and errors show."""

    prompt_id: str
    step: str | None = None
    label: str = ""


@dataclass(frozen=True)
class Library:
    custom: tuple[Prompt, ...] = ()

    def get(self, prompt_id: str) -> PromptLike | None:
        return builtin(prompt_id) or next((p for p in self.custom if p.id == prompt_id), None)

    def all(self) -> list[PromptLike]:
        return [*all_builtins(), *self.custom]

    def exists(self, prompt_id: str) -> bool:
        return self.get(prompt_id) is not None

    def text(self, prompt_id: str | None, fallback: str) -> str:
        """The text by reference; no reference — the feature's built-in prompt."""
        if not prompt_id:
            return builtin_text(fallback)
        found = self.get(prompt_id)
        if found is None:
            raise PromptMissing(prompt_id)
        return found.text

    def resolve_step(self, refs: dict[str, str] | None, step: str) -> str:
        """`step` is the full `feature.step`; the preset's map keeps the short step key."""
        short = step.split(".", 1)[1] if "." in step else step
        return self.text((refs or {}).get(short), STEP_BUILTINS[step])

    def check_use(self, use: Use) -> list[str]:
        """What is wrong with the prompt in this place: missing text/tool mentions."""
        found = self.get(use.prompt_id)
        if found is None:
            return [f"{use.label}: нет промпта {use.prompt_id!r}"]
        errors: list[str] = []
        missing = missing_mentions(found.text, found.requires)
        if missing:
            errors.append(
                f"{use.label}: в промпте {use.prompt_id!r} нет обязательных упоминаний: "
                + ", ".join(repr(m) for m in missing)
            )
        mentions = STEP_MENTIONS.get(use.step or "")
        if mentions:
            haystack = normalized(found.text).casefold()
            if not any(normalized(m).casefold() in haystack for m in mentions):
                errors.append(
                    f"{use.label}: промпт {use.prompt_id!r} должен упоминать хотя бы одно из: "
                    + ", ".join(mentions)
                )
        return errors

    def check_uses(self, uses: Iterable[Use]) -> list[str]:
        errors: list[str] = []
        for use in uses:
            errors.extend(self.check_use(use))
        return errors


def get_library() -> Library:
    from vacancy_aggregator.prompts.store import get_prompt_store

    return Library(tuple(get_prompt_store().load().prompts))
