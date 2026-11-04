"""Company registry (spec 021)

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-05 12:00:00.000000

The registry is filled by the application (`companies.registry.sync_all` on start), not here:
the key of a name is computed by code that may change, a migration must stay as it was.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0020"
down_revision: Union[str, Sequence[str], None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Lower case, ё → е, spaces at the edges dropped and runs of them collapsed (spec 021 §2).
NORM_FUNCTION = r"""
CREATE OR REPLACE FUNCTION va_company_norm(value text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE RETURNS NULL ON NULL INPUT
AS $$ SELECT nullif(lower(translate(btrim(regexp_replace(value, '\s+', ' ', 'g')), 'Ёё', 'ее')), '') $$
"""


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(NORM_FUNCTION)
    op.create_table(
        "companies",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("uq_companies_name", "companies", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "company_names",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "company_id",
            sa.BigInteger(),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("norm", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("origin IN ('auto', 'manual')", name="ck_company_names_origin"),
        sa.UniqueConstraint("norm", name="company_names_norm_key"),
    )
    op.create_index("ix_company_names_company_id", "company_names", ["company_id"])
    op.create_index("ix_company_names_key", "company_names", ["key"])
    op.create_table(
        "company_distinct_pairs",
        sa.Column(
            "a_id",
            sa.BigInteger(),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "b_id",
            sa.BigInteger(),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("a_id < b_id", name="ck_company_distinct_pairs_order"),
    )
    op.create_index("ix_company_distinct_pairs_b_id", "company_distinct_pairs", ["b_id"])
    op.create_index(
        "ix_vacancies_company_norm",
        "vacancies",
        [sa.text("va_company_norm(effective_metadata ->> 'company')")],
    )
    op.create_index(
        "ix_vacancy_groups_company_norm",
        "vacancy_groups",
        [sa.text("va_company_norm(metadata ->> 'company')")],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_vacancy_groups_company_norm", table_name="vacancy_groups")
    op.drop_index("ix_vacancies_company_norm", table_name="vacancies")
    op.drop_table("company_distinct_pairs")
    op.drop_table("company_names")
    op.drop_table("companies")
    op.execute("DROP FUNCTION va_company_norm(text)")
