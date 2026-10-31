"""The prompt of a cover letter (spec 015 §4.1). Pure: vacancy, resume and language in.

The user message is assembled here in a fixed format; the system prompt comes from the preset
(the built-in one when the preset has none). The resume never carries the contacts.
"""

from dataclasses import dataclass, field

from vacancy_aggregator.cv.model import Lang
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
    """What the resume shows, as plain text — without the contacts (spec §4.1)."""
    out = [cv.name, cv.title]
    if cv.location:
        out.append(cv.location)
    if cv.about.strip():
        out += ["", cv.about.strip()]
    if cv.companies:
        out += ["", cv.labels.get("experience", "Опыт")]
        for c in cv.companies:
            head = " · ".join(x for x in (c.position, c.name, c.location, c.dates) if x)
            out += ["", head]
            out += [f"- {p.text}" for p in c.projects]
            out += [f"- {a.text}" for a in c.achievements]
            if c.stack:
                out.append(f"{cv.labels.get('stack', 'Стек')}: {', '.join(c.stack)}")
    if cv.skills or cv.extra_skills:
        out += ["", cv.labels.get("skills", "Навыки")]
        out += [f"{g.name}: {', '.join(g.skills)}" for g in cv.skills if g.skills]
        if cv.extra_skills:
            out.append(", ".join(cv.extra_skills))
    if cv.education:
        out += ["", cv.labels.get("education", "Образование")]
        out += [
            " · ".join(x for x in (e.name, e.qualification, e.dates) if x) for e in cv.education
        ]
    if cv.languages:
        out += ["", cv.labels.get("languages", "Языки")]
        out.append(
            ", ".join(f"{lg.name} — {lg.level}" if lg.level else lg.name for lg in cv.languages)
        )
    return "\n".join(out).strip()


def user_prompt(vacancy: VacancyInput, resume: str, lang: Lang) -> str:
    """`resume` — the resume's text, or `PDF_PLACEHOLDER` when the PDF goes as a file."""
    return (
        f"## Вакансия\n\n{vacancy_block(vacancy)}\n\n"
        f"## Резюме\n\n{resume.strip()}\n\n"
        f"## Язык письма\n\n{LANG_NAMES[lang]}"
    )
