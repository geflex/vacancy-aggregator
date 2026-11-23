"""run lists and digest state (spec 039)

Revision ID: 0040
Revises: 0039
Create Date: 2026-11-23 22:52:43.293672

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0040"
down_revision: Union[str, Sequence[str], None] = "0039"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "notification_digest_state",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "run_vacancies",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("vacancy_id", sa.BigInteger(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("company", sa.Text(), nullable=True),
        sa.Column("salary", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_new", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_updated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_returned", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("auto_linked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vacancy_id"], ["vacancies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "vacancy_id", name="uq_run_vacancies_run_vacancy"),
    )
    op.create_index(
        "ix_run_vacancies_run_position", "run_vacancies", ["run_id", "position"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_run_vacancies_run_position", table_name="run_vacancies")
    op.drop_table("run_vacancies")
    op.drop_table("notification_digest_state")
