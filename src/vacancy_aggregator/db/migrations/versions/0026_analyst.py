"""The analyst (spec 025): read-only views in schema `analyst`, role `va_analyst`, run journal

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-10 12:00:00.000000

The role belongs to the whole server, not to this database: copies of the database (branch
stands, test databases) see it as is. It is created without login; `va db upgrade` gives it a
password from VA_ANALYST_DB_PASSWORD (spec 025 §5 p.1). The downgrade keeps it for the same reason.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0026"
down_revision: Union[str, Sequence[str], None] = "0025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLE = "va_analyst"
MD = "v.effective_metadata"


def _typed(field: str, jsonb_type: str, cast: str) -> str:
    """A metadata field cast to `cast` if it holds a `jsonb_type`, else NULL: one vacancy's odd
    value must not break a query over all of them."""
    return (
        f"CASE WHEN jsonb_typeof({MD} -> '{field}') = '{jsonb_type}'"
        f" THEN ({MD} ->> '{field}')::{cast} END"
    )


def _text(field: str) -> str:
    return f"CASE WHEN jsonb_typeof({MD} -> '{field}') = 'string' THEN {MD} ->> '{field}' END"


def _as_list(field: str) -> str:
    """A list field as a jsonb array; a single string as a list of one."""
    value = f"{MD} -> '{field}'"
    return (
        f"CASE jsonb_typeof({value}) WHEN 'array' THEN {value}"
        f" WHEN 'string' THEN jsonb_build_array({value}) ELSE '[]'::jsonb END"
    )


VACANCIES = f"""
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
    v.is_archived,
    g.hidden,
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

SKILLS = f"""
CREATE VIEW analyst.vacancy_skills AS
SELECT
    v.id AS vacancy_id,
    CASE jsonb_typeof(e) WHEN 'object' THEN e ->> 'name' ELSE e #>> '{{}}' END AS skill,
    COALESCE(CASE WHEN jsonb_typeof(e -> 'extracted') = 'boolean'
        THEN (e ->> 'extracted')::boolean END, false) AS extracted,
    COALESCE(CASE WHEN jsonb_typeof(e -> 'optional') = 'boolean'
        THEN (e ->> 'optional')::boolean END, false) AS optional,
    CASE WHEN jsonb_typeof(e -> 'min_years') = 'number'
        THEN (e ->> 'min_years')::numeric END AS min_years
FROM vacancies v
CROSS JOIN LATERAL jsonb_array_elements(
    CASE WHEN jsonb_typeof({MD} -> 'skills') = 'array' THEN {MD} -> 'skills' ELSE '[]'::jsonb END
) AS e
WHERE jsonb_typeof(e) = 'string' OR (jsonb_typeof(e) = 'object' AND e ? 'name')
"""

# view, metadata field, column
LISTS = [
    ("vacancy_specializations", "specialization", "specialization"),
    ("vacancy_work_formats", "work_format", "work_format"),
    ("vacancy_places", "place", "place"),
    ("vacancy_tags", "tags", "tag"),
    ("vacancy_contacts", "contacts", "contact"),
]

PLATFORM_FIELDS = f"""
CREATE VIEW analyst.vacancy_platform_fields AS
SELECT
    v.id AS vacancy_id,
    split_part(f.key, '.', 1) AS platform,
    f.key AS field,
    f.value,
    CASE jsonb_typeof(f.value)
        WHEN 'array' THEN (SELECT string_agg(x #>> '{{}}', ', ') FROM jsonb_array_elements(f.value) x)
        WHEN 'string' THEN f.value #>> '{{}}'
        ELSE f.value::text
    END AS value_text
FROM vacancies v
CROSS JOIN LATERAL jsonb_each({MD}) AS f
WHERE strpos(f.key, '.') > 0
"""

PLAIN = [
    "CREATE VIEW analyst.companies AS SELECT id, name FROM companies",
    "CREATE VIEW analyst.sources AS SELECT id, platform, name, enabled FROM sources",
    "CREATE VIEW analyst.runs AS SELECT id, source_id, status, started_at, finished_at,"
    " fetched, created, updated, error FROM runs",
]


def _setting(name: str) -> str:
    """Rows a run passes in a transaction setting (spec 025 §3.1); empty without it."""
    return (
        f"jsonb_array_elements(COALESCE(NULLIF(current_setting('va.{name}', true), ''), '[]')"
        "::jsonb) AS e"
    )


# The skill match by profile (spec 025 §3.1): computed in Python per run, read from settings.
MATCH = [
    "CREATE VIEW analyst.vacancy_match AS"
    " SELECT (e ->> 0)::bigint AS vacancy_id, (e ->> 1)::int AS score"
    f" FROM {_setting('match_scores')}",
    "CREATE VIEW analyst.vacancy_missing_skills AS"
    " SELECT (e ->> 0)::bigint AS vacancy_id, e ->> 1 AS skill"
    f" FROM {_setting('match_missing')}",
    "CREATE VIEW analyst.vacancy_short_skills AS"
    " SELECT (e ->> 0)::bigint AS vacancy_id, e ->> 1 AS skill,"
    " (e ->> 2)::numeric AS years, (e ->> 3)::numeric AS min_years"
    f" FROM {_setting('match_short')}",
]


def upgrade() -> None:
    op.create_table(
        "analyst_runs",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("preset_id", sa.Text(), nullable=True),
        sa.Column("provider_id", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "prompts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "attempts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("sql", sa.Text(), nullable=True),
        sa.Column("answer", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "tokens",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("wrong", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("wrong_comment", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_analyst_runs_created_at", "analyst_runs", [sa.text("created_at DESC")])

    op.execute("CREATE SCHEMA analyst")
    op.execute(VACANCIES)
    op.execute(SKILLS)
    for view, field, column in LISTS:
        op.execute(
            f"CREATE VIEW analyst.{view} AS SELECT v.id AS vacancy_id, e.value AS {column}"
            f" FROM vacancies v CROSS JOIN LATERAL jsonb_array_elements_text({_as_list(field)})"
            " AS e(value)"
        )
    op.execute(PLATFORM_FIELDS)
    for sql in PLAIN + MATCH:
        op.execute(sql)

    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{ROLE}') THEN"
        f" CREATE ROLE {ROLE} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT USAGE ON SCHEMA analyst TO {ROLE}")
    op.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA analyst TO {ROLE}")


def downgrade() -> None:
    op.execute("DROP SCHEMA analyst CASCADE")
    op.drop_index("ix_analyst_runs_created_at", table_name="analyst_runs")
    op.drop_table("analyst_runs")
