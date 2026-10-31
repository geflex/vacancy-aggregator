"""when a position was hidden (spec 014 §5, «Скрыто»)

Revision ID: 0014
Revises: 0013
Create Date: 2026-10-31 21:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0014"
down_revision: Union[str, Sequence[str], None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Positions hidden before this have no date: they are not in any day's «Скрыто».
    op.add_column(
        "vacancy_groups", sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("vacancy_groups", "hidden_at")
