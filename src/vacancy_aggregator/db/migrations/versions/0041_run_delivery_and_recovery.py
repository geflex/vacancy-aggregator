"""run delivery and recovery (spec 040)

Revision ID: 0041
Revises: 0040
Create Date: 2026-11-24 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0041"
down_revision: Union[str, Sequence[str], None] = "0040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("runs", sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("interrupted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("recovery_of_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_runs_recovery_of_id_runs",
        "runs",
        "runs",
        ["recovery_of_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_runs_pending_notify",
        "runs",
        ["finished_at"],
        unique=False,
        postgresql_where=sa.text("notified_at IS NULL AND notify AND finished_at IS NOT NULL"),
    )
    op.create_index(
        "ix_runs_recovery",
        "runs",
        ["interrupted_at"],
        unique=False,
        postgresql_where=sa.text("interrupted_at IS NOT NULL AND recovery_of_id IS NULL"),
    )
    # Runs finished before spec 040 have no lists and were already reported: never resend them.
    op.execute(
        "UPDATE runs SET notified_at = finished_at "
        "WHERE finished_at IS NOT NULL AND notified_at IS NULL"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_runs_recovery", table_name="runs")
    op.drop_index("ix_runs_pending_notify", table_name="runs")
    op.drop_constraint("fk_runs_recovery_of_id_runs", "runs", type_="foreignkey")
    op.drop_column("runs", "recovery_of_id")
    op.drop_column("runs", "interrupted_at")
    op.drop_column("runs", "notified_at")
