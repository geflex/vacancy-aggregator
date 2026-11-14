"""Hiding reasons and returning hidden positions (spec 029)

Revision ID: 0030
Revises: 0029
Create Date: 2026-11-14 22:00:00.000000

`vacancy_groups`: why a position was hidden (§3.1), the employer's values of the watched fields
at that moment (§3.3), and the mark «returned» with what changed (§4.3).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0030"
down_revision: Union[str, Sequence[str], None] = "0029"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "vacancy_groups",
        sa.Column(
            "hide_reasons",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
    )
    op.add_column(
        "vacancy_groups",
        sa.Column("hide_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "vacancy_groups", sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "vacancy_groups",
        sa.Column("returned_changes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("vacancy_groups", "returned_changes")
    op.drop_column("vacancy_groups", "returned_at")
    op.drop_column("vacancy_groups", "hide_snapshot")
    op.drop_column("vacancy_groups", "hide_reasons")
