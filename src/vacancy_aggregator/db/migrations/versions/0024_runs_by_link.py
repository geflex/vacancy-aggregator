"""Runs adding a vacancy by a link (spec 023)

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-06 21:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0024"
down_revision: Union[str, Sequence[str], None] = "0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("link", sa.Text(), nullable=True))
    op.add_column("runs", sa.Column("link_source", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "link_source")
    op.drop_column("runs", "link")
