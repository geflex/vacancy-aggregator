"""The prompt of a cover letter (spec 015 §4.1). Pure: vacancy, resume and language in.

The user message is assembled here in a fixed format; the system prompt comes from the preset
(the built-in one when the preset has none). The resume never carries the contacts.
"""

from dataclasses import dataclass, field

from vacancy_aggregator.cv.model import Lang
from vacancy_aggregator.cv.render import builtin_templates, render
from vacancy_aggregator.cv.resolve import ResolvedCv

DEFAULT_SYSTEM_PROMPT = """\
Ты помогаешь разработчику писать сопроводительные письма к откликам на вакансии.

Напиши письмо по вакансии и резюме из сообщения пользователя:
- на языке, указанном в блоке «Язык письма»;
- коротко: 4–7 предложений, без заголовка, темы письма и подписи с контактами;
- покажи, чем опыт из резюме подходит под задачи и стек вакансии, с 1–2 конкретными примерами;
- опирайся только на резюме: не выдумывай опыт, навыки, компании и цифры, которых там нет;
- без шаблонных фраз («я давно мечтал», «ваша компания — лидер рынка») и без лести;
- если в резюме нет требуемого навыка, не упоминай его и не оправдывайся.

Ответь только текстом письма, без пояснений и Markdown-разметки."""

LANG_NAMES: dict[Lang, str] = {"ru": "русский", "en": "английский (English)"}
PDF_PLACEHOLDER = "Резюме — во вложенном PDF-файле «{name}»."


@dataclass(frozen=True)
class VacancyInput:
    title: str
    company: str | None = None
    description: str = ""
    skills: list[str] = field(default_factory=list)
    grade: str | None = None


def vacancy_block(v: VacancyInput) -> str:
    lines = [f"Должность: {v.title}"]
    if v.company:
        lines.append(f"Компания: {v.company}")
    if v.grade:
        lines.append(f"Грейд: {v.grade}")
    if v.skills:
        lines.append(f"Навыки: {', '.join(v.skills)}")
    if v.description.strip():
        lines += ["", "Описание:", v.description.strip()]
    return "\n".join(lines)


def resume_text(cv: ResolvedCv) -> str:
    """The resume as the built-in TXT template shows it (the TXT preview) — without the contacts
    (spec §4.1): projects and achievements go as separate lists, grouped as in the resume."""
    return render(cv.model_copy(update={"contacts": []}), builtin_templates()["builtin:text"])


def user_prompt(vacancy: VacancyInput, resume: str, lang: Lang) -> str:
    """`resume` — the resume's text, or `PDF_PLACEHOLDER` when the PDF goes as a file.

    The resume goes first: with the system prompt it makes a prefix shared by generations for
    different vacancies, which providers with automatic prefix caching bill cheaper (spec §4.1).
    """
    return (
        f"## Резюме\n\n{resume.strip()}\n\n"
        f"## Вакансия\n\n{vacancy_block(vacancy)}\n\n"
        f"## Язык письма\n\n{LANG_NAMES[lang]}"
    )
