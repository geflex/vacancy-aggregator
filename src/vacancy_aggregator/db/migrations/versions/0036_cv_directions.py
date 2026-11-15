"""Resume directions in the library (spec 031 §6.3): `direction` of snapshots and files

Revision ID: 0036
Revises: 0035
Create Date: 2026-11-15 23:00:00.000000

The direction is stored as its specialization's canonical name (not the profile's direction id),
so a snapshot keeps it after the direction is deleted. Existing rows — without a direction.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0036"
down_revision: Union[str, Sequence[str], None] = "0035"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cv_snapshots", sa.Column("direction", sa.Text(), nullable=True))
    op.add_column("cv_files", sa.Column("direction", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("cv_files", "direction")
    op.drop_column("cv_snapshots", "direction")
