"""The schema description for the model (spec 025 §3): the hand-written `schema.md` plus what is
in the database right now — the short part only: enumerated values, platforms, names of platform
fields. Dictionaries (sources, places, skills, companies…) are looked up (§4.2)."""

from pathlib import Path

from vacancy_aggregator.analyst.lookup import FETCH_LIMIT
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
    "SELECT platform, string_agg(DISTINCT field, ', ' ORDER BY field)"
    " FROM analyst.vacancy_platform_fields GROUP BY 1 ORDER BY 1"
)


def _values(result: Result) -> str:
    return ", ".join(
        f"{'NULL' if value is None else value} ({count})" for value, count in result.rows
    )


async def describe(sandbox: Sandbox, *, profile_filled: bool) -> str:
    queries = [sql for _, sql in _VALUES] + [_TOTALS, _FIELDS]
    results = await sandbox.run_many(queries, row_limit=FETCH_LIMIT)
    values, (totals, fields) = results[: len(_VALUES)], results[len(_VALUES) :]
    vacancies, positions = totals.rows[0]
    lines = [
        STATIC.rstrip(),
        "",
        "## Сейчас в базе",
        "",
        f"- Вакансий: {vacancies}, позиций: {positions}.",
    ]
    lines += [f"- `{label}`: {_values(r)}" for (label, _), r in zip(_VALUES, values, strict=True)]
    lines.append("- Поля площадок (`field`; значения — поиском `platform_fields`):")
    lines += [f"  - {platform}: {names}" for platform, names in fields.rows]
    if not profile_filled:
        lines.append(
            "- Профиль резюме пользователя пуст: таблицы совпадения навыков пусты; если вопрос про"
            " совпадение, скажи, что сначала нужно заполнить профиль."
        )
    return "\n".join(lines) + "\n"
