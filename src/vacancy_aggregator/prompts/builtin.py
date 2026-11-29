"""Built-in prompts (spec 050 §3.3): the texts come with the code and are read-only.

Every feature's default instruction lives here, so the library can show and copy any of them and
features do not depend on each other's prompt files.
"""

from dataclasses import dataclass
from pathlib import Path

PROMPTS_DIR = Path(__file__).parent / "builtin_texts"

CHAT_BASE = "builtin.chat"
DEFAULT_PRESET_PROMPT = "builtin.cover-letter"


@dataclass(frozen=True)
class BuiltinPrompt:
    id: str
    name: str
    filename: str
    step: str | None = None
    requires: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        return (PROMPTS_DIR / self.filename).read_text(encoding="utf-8").strip()

    @property
    def for_(self) -> tuple[str, ...]:
        """The places the prompt is meant for (spec 055 §6.1)."""
        if self.step is not None:
            return (self.step,)
        if self.id == "builtin.cover-letter":
            return ("cover_letter",)
        return ("prompt",)


# The order is the order in the library and in prompt pickers.
BUILTINS: dict[str, BuiltinPrompt] = {
    p.id: p
    for p in (
        BuiltinPrompt(CHAT_BASE, "Базовая инструкция чата", "chat.txt"),
        BuiltinPrompt(DEFAULT_PRESET_PROMPT, "Сопроводительное", "cover-letter.txt"),
        BuiltinPrompt(
            "builtin.analyst.generate_sql",
            "Аналитик: SQL-запрос",
            "analyst.generate_sql.txt",
            step="analyst.generate_sql",
        ),
        BuiltinPrompt(
            "builtin.analyst.answer",
            "Аналитик: ответ",
            "analyst.answer.txt",
            step="analyst.answer",
        ),
        BuiltinPrompt(
            "builtin.interview.ask",
            "Собеседование: вопрос",
            "interview.ask.txt",
            step="interview.ask",
            requires=("Question",),
        ),
        BuiltinPrompt(
            "builtin.interview.grade",
            "Собеседование: оценка",
            "interview.grade.txt",
            step="interview.grade",
        ),
        BuiltinPrompt(
            "builtin.interview.dont_know",
            "Собеседование: объяснение",
            "interview.dont_know.txt",
            step="interview.dont_know",
            requires=("Reference",),
        ),
        BuiltinPrompt(
            "builtin.tailor.suggest",
            "Адаптация резюме: правки",
            "tailor.suggest.txt",
            step="tailor.suggest",
            requires=("TailorReply",),
        ),
        BuiltinPrompt(
            "builtin.metadata.fill",
            "Метаданные: дозаполнение",
            "metadata.fill.txt",
            step="metadata.fill",
            requires=("MetadataFillReply",),
        ),
        BuiltinPrompt(
            "builtin.feed-review.triage",
            "Разбор ленты: триаж",
            "feed-review-triage.txt",
            step="feed_review.triage",
            requires=("FeedTriageReply",),
        ),
        BuiltinPrompt(
            "builtin.feed-review.decide",
            "Разбор ленты: решение",
            "feed-review-decide.txt",
            step="feed_review.decide",
            requires=("FeedDecisionReply",),
        ),
    )
}

STEP_BUILTINS: dict[str, str] = {p.step: p.id for p in BUILTINS.values() if p.step is not None}

# A step whose prompt must keep the tool call: at least one of the mentions (spec 050 §3.5).
STEP_MENTIONS: dict[str, tuple[str, ...]] = {
    "tailor.suggest": ("TailorReply",),
    "metadata.fill": ("MetadataFillReply",),
    "analyst.generate_sql": ("run_sql", "lookup", "cannot_answer"),
    "interview.ask": ("Question",),
    "interview.dont_know": ("Reference",),
    "feed_review.triage": ("FeedTriageReply",),
    "feed_review.decide": ("FeedDecisionReply",),
}


def builtin(prompt_id: str) -> BuiltinPrompt | None:
    return BUILTINS.get(prompt_id)


def builtin_text(prompt_id: str) -> str:
    return BUILTINS[prompt_id].text


def all_builtins() -> list[BuiltinPrompt]:
    return list(BUILTINS.values())
