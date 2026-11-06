"""Snapshots lose «has skills without experience» (spec 018 §3.7)

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-06 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0022"
down_revision: Union[str, Sequence[str], None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_column("cv_snapshots", "has_extra_skills")


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column(
        "cv_snapshots",
        sa.Column(
            "has_extra_skills", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
