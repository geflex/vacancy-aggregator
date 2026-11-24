"""run progress (spec 040 §5.3)

Revision ID: 0042
Revises: 0041
Create Date: 2026-11-24 21:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0042"
down_revision: Union[str, Sequence[str], None] = "0041"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("runs", sa.Column("progress_at", sa.DateTime(timezone=True), nullable=True))
    # A run started by the old code has no progress marker yet: the stall guard counts from its
    # start, so a hanging run is caught by the new code after the upgrade too.
    op.execute(
        "UPDATE runs SET progress_at = started_at "
        "WHERE status = 'running' AND progress_at IS NULL AND started_at IS NOT NULL"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("runs", "progress_at")
