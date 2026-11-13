"""The analyst (spec 025, revision 2026-11-14): new columns of `analyst.vacancies`, the places
registry as `analyst.places`, lookups in the run journal

Revision ID: 0028
Revises: 0027
Create Date: 2026-11-14 12:00:00.000000

`analyst.vacancies` gets `updated_at`, `link_pending`, `link_score`, `hidden_at` and the
position's `priority` (§3). A column cannot be added to the middle of a view, so the view is
dropped and created again; nothing depends on it. `analyst.places` reads the registry's nodes
from a transaction setting, like the match views (§3.2): the tree lives in `config/places.yaml`.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0028"
down_revision: Union[str, Sequence[str], None] = "0027"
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
    """The view as of 0026 (`new=False`) or with this revision's columns."""
    seen = "v.last_seen_at,\n    v.updated_at," if new else "v.last_seen_at,"
    archived = "v.is_archived,\n    v.link_pending,\n    v.link_score," if new else "v.is_archived,"
    hidden = "g.hidden,\n    g.hidden_at,\n    g.priority," if new else "g.hidden,"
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
    {seen}
    {archived}
    {hidden}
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


# [[place, kind, country], …] from the setting `va.places` (spec 025 §3.2); empty without it.
PLACES = """
CREATE VIEW analyst.places AS
SELECT e ->> 0 AS place, e ->> 1 AS kind, e ->> 2 AS country
FROM jsonb_array_elements(
    COALESCE(NULLIF(current_setting('va.places', true), ''), '[]')::jsonb
) AS e
"""


def upgrade() -> None:
    op.add_column(
        "analyst_runs",
        sa.Column(
            "lookups",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.execute("DROP VIEW analyst.vacancies")
    op.execute(_vacancies(new=True))
    op.execute(PLACES)
    op.execute(f"GRANT SELECT ON analyst.vacancies, analyst.places TO {ROLE}")


def downgrade() -> None:
    op.execute("DROP VIEW analyst.places")
    op.execute("DROP VIEW analyst.vacancies")
    op.execute(_vacancies(new=False))
    op.execute(f"GRANT SELECT ON analyst.vacancies TO {ROLE}")
    op.drop_column("analyst_runs", "lookups")
