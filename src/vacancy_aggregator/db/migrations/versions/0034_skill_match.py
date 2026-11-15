"""The skill match score in Postgres (spec 011 §6.8, backlog B86)

Revision ID: 0034
Revises: 0033
Create Date: 2026-11-15 18:00:00.000000

`va_skill_match(skills, mine, floor)` — a vacancy's `skills` against «my skills» (the skill's
name in lower case → years, null — without years): one row `(score, missing, short)`, none when
the vacancy has no skills or mine are empty. `floor` — the least the missing weight is divided by
(4 for «few skills», spec 011 §6.2; 0 — off). A set-returning SQL function, so the planner inlines it
into `LATERAL` of the feed's query instead of calling it per row. The analyst's match views
(spec 025 §3.1) read it with the profile's skills from one transaction setting.
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0034"
down_revision: Union[str, Sequence[str], None] = "0033"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Spec 011 §6.2: weight 1 (required) or 0.5 (optional); coverage 0 without the skill, 1 when no
# years are asked, 0.5 without years of mine against asked ones (018 §3.6), else years / asked.
# Names are canonical and not repeated (007 §3.2), so they are compared in lower case as is.
# The missing weight is divided by max(Σ weight, floor): with few skills, unknown ones count as
# covered up to `floor`.
MATCH_FUNCTION = r"""
CREATE OR REPLACE FUNCTION va_skill_match(skills jsonb, mine jsonb, floor float8 DEFAULT 0)
RETURNS TABLE (score int, missing jsonb, short jsonb)
LANGUAGE sql IMMUTABLE PARALLEL SAFE
AS $$
SELECT round((100 * (1 - (sum(weight) - sum(weight * coverage))
                         / greatest(sum(weight), floor)))::numeric)::int,
       coalesce(jsonb_agg(name ORDER BY ord) FILTER (WHERE NOT has AND NOT optional), '[]'),
       coalesce(jsonb_agg(jsonb_build_object('name', name, 'years', round(years::numeric, 1),
                                             'min_years', min_years) ORDER BY ord)
                FILTER (WHERE years > 0 AND min_years > 0 AND coverage < 1), '[]')
FROM (
    SELECT ord, name, optional, has, years, min_years,
           CASE WHEN optional THEN 0.5 ELSE 1 END::float8 AS weight,
           CASE WHEN NOT has THEN 0
                WHEN coalesce(min_years, 0) = 0 THEN 1
                WHEN coalesce(years, 0) = 0 THEN 0.5
                ELSE least(1, years / min_years) END::float8 AS coverage
    FROM (
        SELECT e.ord, e.v ->> 'name' AS name,
               coalesce(e.v ->> 'optional' = 'true', false) AS optional,
               mine -> lower(e.v ->> 'name') IS NOT NULL AS has,
               CASE WHEN jsonb_typeof(mine -> lower(e.v ->> 'name')) = 'number'
                    THEN (mine ->> lower(e.v ->> 'name'))::float8 END AS years,
               CASE WHEN jsonb_typeof(e.v -> 'min_years') = 'number'
                    THEN (e.v ->> 'min_years')::float8 END AS min_years
        FROM jsonb_array_elements(CASE WHEN jsonb_typeof(skills) = 'array' THEN skills END)
             WITH ORDINALITY AS e(v, ord)
    ) item
    WHERE name <> ''
) scored
WHERE mine <> '{}'::jsonb
HAVING sum(weight) > 0
$$
"""

MINE = "COALESCE(NULLIF(current_setting('va.match_mine', true), ''), '{}')::jsonb"
FLOOR = "COALESCE(NULLIF(current_setting('va.match_floor', true), ''), '0')::float8"
# Vacancies scored by their position's skills (spec 011 §6.6) against the profile's skills that
# a run passes in `va.match_mine`, with its `va.match_floor` (spec 025 §3.1); none without them.
SCORED = (
    " FROM vacancies v JOIN vacancy_groups g ON g.id = v.group_id"
    f" CROSS JOIN LATERAL va_skill_match(g.metadata -> 'skills', {MINE}, {FLOOR}) AS m"
)
# CREATE OR REPLACE keeps the columns and the analyst role's grants.
VIEWS = [
    f"CREATE OR REPLACE VIEW analyst.vacancy_match AS SELECT v.id AS vacancy_id, m.score{SCORED}",
    "CREATE OR REPLACE VIEW analyst.vacancy_missing_skills AS"
    f" SELECT v.id AS vacancy_id, e.value AS skill{SCORED}"
    " CROSS JOIN LATERAL jsonb_array_elements_text(m.missing) AS e(value)",
    "CREATE OR REPLACE VIEW analyst.vacancy_short_skills AS"
    " SELECT v.id AS vacancy_id, e.value ->> 'name' AS skill,"
    " (e.value ->> 'years')::numeric AS years, (e.value ->> 'min_years')::numeric AS min_years"
    f"{SCORED} CROSS JOIN LATERAL jsonb_array_elements(m.short) AS e(value)",
]


def _setting(name: str) -> str:
    return (
        f"jsonb_array_elements(COALESCE(NULLIF(current_setting('va.{name}', true), ''), '[]')"
        "::jsonb) AS e"
    )


# As migration 0026 made them: scores computed in Python, passed in settings.
OLD_VIEWS = [
    "CREATE OR REPLACE VIEW analyst.vacancy_match AS"
    " SELECT (e ->> 0)::bigint AS vacancy_id, (e ->> 1)::int AS score"
    f" FROM {_setting('match_scores')}",
    "CREATE OR REPLACE VIEW analyst.vacancy_missing_skills AS"
    " SELECT (e ->> 0)::bigint AS vacancy_id, e ->> 1 AS skill"
    f" FROM {_setting('match_missing')}",
    "CREATE OR REPLACE VIEW analyst.vacancy_short_skills AS"
    " SELECT (e ->> 0)::bigint AS vacancy_id, e ->> 1 AS skill,"
    " (e ->> 2)::numeric AS years, (e ->> 3)::numeric AS min_years"
    f" FROM {_setting('match_short')}",
]


def upgrade() -> None:
    op.execute(MATCH_FUNCTION)
    for sql in VIEWS:
        op.execute(sql)


def downgrade() -> None:
    for sql in OLD_VIEWS:
        op.execute(sql)
    op.execute("DROP FUNCTION va_skill_match(jsonb, jsonb, float8)")
