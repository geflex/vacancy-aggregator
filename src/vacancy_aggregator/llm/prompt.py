"""The prompt of a cover letter (spec 015 §4.1). Pure: vacancy, resume and language in.

The user message is assembled here in a fixed format; the system prompt comes from the preset
(the built-in one when the preset has none). The resume never carries the contacts.
"""

from dataclasses import dataclass
from importlib.resources import files
from typing import Any

from pydantic import ValidationError

from vacancy_aggregator.cv.model import Lang
from vacancy_aggregator.cv.render import builtin_templates, render
from vacancy_aggregator.cv.resolve import ResolvedCv

# The built-in system prompt: a file, its lines are longer than the code's limit.
DEFAULT_SYSTEM_PROMPT = (
    files("vacancy_aggregator.llm").joinpath("default_prompt.txt").read_text("utf-8").strip()
)

LANG_NAMES: dict[Lang, str] = {"ru": "русский", "en": "английский (English)"}
PDF_PLACEHOLDER = "Резюме — во вложенном PDF-файле «{name}»."


@dataclass(frozen=True)
class VacancyInput:
    title: str
    company: str | None = None
    description: str = ""


def vacancy_block(v: VacancyInput) -> str:
    lines = [f"Должность: {v.title}"]
    if v.company:
        lines.append(f"Компания: {v.company}")
    if v.description.strip():
        lines += ["", "Описание:", v.description.strip()]
    return "\n".join(lines)


def resume_text(cv: ResolvedCv) -> str:
    """The resume as the built-in TXT template shows it (the TXT preview) — without the contacts
    (spec §4.1): projects and achievements go as separate lists, grouped as in the resume."""
    return render(cv.model_copy(update={"contacts": []}), builtin_templates()["builtin:text"])


def snapshot_text(resolved: dict[str, Any] | None) -> str | None:
    """The snapshot's resume as the built-in TXT template shows it (spec 034 §2), from the stored
    `resolved` CV — without the contacts. None — no `resolved` to build it from (a document
    snapshot or an old one), or it cannot be read."""
    if not resolved or "cv" not in resolved:
        return None
    try:
        cv = ResolvedCv.model_validate(resolved["cv"])
    except ValidationError:
        return None
    return resume_text(cv)


def user_prompt(vacancy: VacancyInput, resume: str, lang: Lang, wishes: str | None = None) -> str:
    """`resume` — the resume's text, or `PDF_PLACEHOLDER` when the PDF goes as a file.

    The resume goes first: with the system prompt it makes a prefix shared by generations for
    different vacancies, which providers with automatic prefix caching bill cheaper (spec §4.1).
    `wishes` — the text after `/cl-write` in the chat (spec 045 §7.2); it does not cancel the letter
    rules of the system prompt.
    """
    parts = [
        f"## Резюме\n\n{resume.strip()}",
        f"## Вакансия\n\n{vacancy_block(vacancy)}",
        f"## Язык письма\n\n{LANG_NAMES[lang]}",
    ]
    if wishes and wishes.strip():
        parts.append(f"## Пожелания пользователя\n\n{wishes.strip()}")
    return "\n\n".join(parts)
