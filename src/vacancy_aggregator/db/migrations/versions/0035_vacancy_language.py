"""The language of a vacancy (spec 030): auto-hiding, exclusions with a reason, run counters

Revision ID: 0035
Revises: 0034
Create Date: 2026-11-15 20:00:00.000000

- `vacancy_groups.hidden_auto` — hidden by the collector, not the user (§7);
- `exclusions.reason` — `manual` or `language` (§8);
- `runs.hidden_language`, `runs.deleted_language` (§7, §8);
- the hiding reason `language` meant the English level: it becomes `english` in positions and
  saved filters; `language` is now the language of the text (§3);
- the analyst: `hidden_auto` in `analyst.vacancies` (recreated, as in 0032) and
  `analyst.vacancy_languages`.
"""

from typing import Sequence, Union
from urllib.parse import quote, unquote

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0035"
down_revision: Union[str, Sequence[str], None] = "0034"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLE = "va_analyst"
MD = "v.effective_metadata"


def _typed(field: str, jsonb_type: str, cast: str) -> str:
    return (
        f"CASE WHEN jsonb_typeof({MD} -> '{field}') = '{jsonb_type}'"
        f" THEN ({MD} ->> '{field}')::{cast} END"
    )


def _text(field: str) -> str:
    return f"CASE WHEN jsonb_typeof({MD} -> '{field}') = 'string' THEN {MD} ->> '{field}' END"


def _vacancies(new: bool) -> str:
    """The view as of 0032 (`new=False`) or with `hidden_auto`."""
    auto = "\n    g.hidden_auto," if new else ""
    return f"""
CREATE VIEW analyst.vacancies AS
SELECT
    v.id,
    v.group_id AS position_id,
    v.source_id,
    s.platform,
    v.effective_title AS title,
    v.url,
    v.published_at,
    v.first_seen_at,
    v.last_seen_at,
    v.updated_at,
    v.is_archived,
    v.link_pending,
    v.link_score,
    g.hidden,
    g.hidden_at,
    g.hide_reasons,
    g.returned_at,{auto}
    g.priority,
    g.notes <> '' AS has_notes,
    {_text("company")} AS company,
    cn.company_id,
    {_text("seniority")} AS seniority,
    {_text("employment")} AS employment,
    {_typed("experience_min", "number", "numeric")} AS experience_min,
    {_text("english_level")} AS english_level,
    {_typed("salary_from", "number", "numeric")} AS salary_from,
    {_typed("salary_to", "number", "numeric")} AS salary_to,
    {_text("salary_currency")} AS salary_currency,
    {_text("salary_period")} AS salary_period,
    {_typed("salary_gross", "boolean", "boolean")} AS salary_gross,
    v.effective_description AS description
FROM vacancies v
JOIN sources s ON s.id = v.source_id
JOIN vacancy_groups g ON g.id = v.group_id
LEFT JOIN company_names cn ON cn.norm = va_company_norm({MD} ->> 'company')
"""


LANGUAGES = f"""
CREATE VIEW analyst.vacancy_languages AS
SELECT v.id AS vacancy_id, e.value AS language
FROM vacancies v
CROSS JOIN LATERAL jsonb_array_elements_text(
    CASE jsonb_typeof({MD} -> 'language') WHEN 'array' THEN {MD} -> 'language' ELSE '[]'::jsonb END
) AS e(value)
"""


def _recreate(new: bool) -> None:
    op.execute("DROP VIEW analyst.vacancies")
    op.execute(_vacancies(new))
    op.execute(f"GRANT SELECT ON analyst.vacancies TO {ROLE}")


def _rename_reason(query: str, old: str, new: str) -> str:
    """`hide_reasons=salary,language` → `…,english` in a saved filter's query string."""
    parts = []
    for part in query.split("&"):
        key, sep, value = part.partition("=")
        if key == "hide_reasons" and sep:
            encoded = "%2C" in value.upper()
            items = [new if item == old else item for item in unquote(value).split(",")]
            value = quote(",".join(items), safe="" if encoded else ",")
        parts.append(f"{key}{sep}{value}")
    return "&".join(parts)


def _rename_saved_filters(old: str, new: str) -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, query FROM saved_filters WHERE query LIKE '%hide_reasons=%'")
    ).all()
    for row in rows:
        query = _rename_reason(row.query, old, new)
        if query != row.query:
            conn.execute(
                sa.text("UPDATE saved_filters SET query = :q WHERE id = :id"),
                {"q": query, "id": row.id},
            )


def upgrade() -> None:
    op.add_column(
        "vacancy_groups",
        sa.Column("hidden_auto", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "exclusions",
        sa.Column("reason", sa.Text(), server_default=sa.text("'manual'"), nullable=False),
    )
    op.create_check_constraint(
        "ck_exclusions_reason", "exclusions", "reason IN ('manual', 'language')"
    )
    for column in ("hidden_language", "deleted_language"):
        op.add_column(
            "runs",
            sa.Column(column, sa.Integer(), server_default=sa.text("0"), nullable=False),
        )
    op.execute(
        "UPDATE vacancy_groups SET hide_reasons = array_replace(hide_reasons, 'language', 'english')"
        " WHERE 'language' = ANY(hide_reasons)"
    )
    _rename_saved_filters("language", "english")
    _recreate(new=True)
    op.execute(LANGUAGES)
    op.execute(f"GRANT SELECT ON analyst.vacancy_languages TO {ROLE}")


def downgrade() -> None:
    op.execute("DROP VIEW analyst.vacancy_languages")
    _recreate(new=False)
    # The language of the text has no place before 0035: such reasons go.
    op.execute(
        "UPDATE vacancy_groups SET hide_reasons = array_remove(hide_reasons, 'language')"
        " WHERE 'language' = ANY(hide_reasons)"
    )
    op.execute(
        "UPDATE vacancy_groups SET hide_reasons = array_replace(hide_reasons, 'english', 'language')"
        " WHERE 'english' = ANY(hide_reasons)"
    )
    _rename_saved_filters("english", "language")
    for column in ("deleted_language", "hidden_language"):
        op.drop_column("runs", column)
    op.drop_constraint("ck_exclusions_reason", "exclusions", type_="check")
    op.drop_column("exclusions", "reason")
    op.drop_column("vacancy_groups", "hidden_auto")
