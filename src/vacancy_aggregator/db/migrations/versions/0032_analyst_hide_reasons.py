"""The analyst (spec 025, revision 2026-11-14): hiding reasons and returns in `analyst.vacancies`

Revision ID: 0032
Revises: 0031
Create Date: 2026-11-14 22:00:00.000000

`analyst.vacancies` gets the position's `hide_reasons` and `returned_at` (spec 029) after
`hidden_at`. A column cannot be added to the middle of a view, so the view is dropped and
created again, as in 0028; nothing depends on it.
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0032"
down_revision: Union[str, Sequence[str], None] = "0031"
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
    """The view as of 0028 (`new=False`) or with this revision's columns."""
    hiding = "g.hidden_at,\n    g.hide_reasons,\n    g.returned_at," if new else "g.hidden_at,"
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
    {hiding}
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


def _recreate(new: bool) -> None:
    op.execute("DROP VIEW analyst.vacancies")
    op.execute(_vacancies(new))
    op.execute(f"GRANT SELECT ON analyst.vacancies TO {ROLE}")


def upgrade() -> None:
    _recreate(new=True)


def downgrade() -> None:
    _recreate(new=False)
