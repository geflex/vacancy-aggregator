"""The schema description for the model (spec 025 §3): the hand-written `schema.md` plus what is
in the database right now — enumerated values, platforms, platform fields."""

from pathlib import Path

from vacancy_aggregator.analyst.sandbox import Result, Sandbox

STATIC = (Path(__file__).parent / "schema.md").read_text(encoding="utf-8")

# label, query returning (value, count)
_VALUES = [
    ("platform", "SELECT platform, count(*) FROM analyst.vacancies GROUP BY 1 ORDER BY 2 DESC"),
    ("seniority", "SELECT seniority, count(*) FROM analyst.vacancies GROUP BY 1 ORDER BY 2 DESC"),
    ("employment", "SELECT employment, count(*) FROM analyst.vacancies GROUP BY 1 ORDER BY 2 DESC"),
    (
        "english_level",
        "SELECT english_level, count(*) FROM analyst.vacancies GROUP BY 1 ORDER BY 2 DESC",
    ),
    (
        "salary_currency",
        "SELECT salary_currency, count(*) FROM analyst.vacancies GROUP BY 1 ORDER BY 2 DESC",
    ),
    (
        "salary_period",
        "SELECT salary_period, count(*) FROM analyst.vacancies GROUP BY 1 ORDER BY 2 DESC",
    ),
    (
        "work_format",
        "SELECT work_format, count(*) FROM analyst.vacancy_work_formats GROUP BY 1 ORDER BY 2 DESC",
    ),
]
_TOTALS = "SELECT count(*), count(DISTINCT position_id) FROM analyst.vacancies"
_FIELDS = (
    "SELECT field, count(DISTINCT vacancy_id), left(min(value_text), 60)"
    " FROM analyst.vacancy_platform_fields GROUP BY 1 ORDER BY 1"
)
_TOP_SPECIALIZATIONS = (
    "SELECT specialization, count(*) FROM analyst.vacancy_specializations"
    " GROUP BY 1 ORDER BY 2 DESC LIMIT 25"
)


def _values(result: Result) -> str:
    return ", ".join(
        f"{'NULL' if value is None else value} ({count})" for value, count in result.rows
    )


async def describe(sandbox: Sandbox, *, profile_filled: bool) -> str:
    queries = [sql for _, sql in _VALUES] + [_TOTALS, _FIELDS, _TOP_SPECIALIZATIONS]
    results = await sandbox.run_many(queries)
    values, (totals, fields, specializations) = results[: len(_VALUES)], results[len(_VALUES) :]
    vacancies, positions = totals.rows[0]
    lines = [
        STATIC.rstrip(),
        "",
        "## Сейчас в базе",
        "",
        f"- Вакансий: {vacancies}, позиций: {positions}.",
    ]
    lines += [f"- `{label}`: {_values(r)}" for (label, _), r in zip(_VALUES, values, strict=True)]
    lines.append(f"- `specialization` (самые частые): {_values(specializations)}")
    lines.append("- Поля площадок (`field`: вакансий, пример `value_text`):")
    lines += [f"  - `{field}`: {count}, «{example}»" for field, count, example in fields.rows]
    if not profile_filled:
        lines.append(
            "- Профиль резюме пользователя пуст: таблицы совпадения навыков пусты; если вопрос про"
            " совпадение, скажи, что сначала нужно заполнить профиль."
        )
    return "\n".join(lines) + "\n"
