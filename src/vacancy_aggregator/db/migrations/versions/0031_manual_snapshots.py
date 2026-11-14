"""Manual snapshots (spec 016 §3.2)

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-14 23:00:00.000000

`cv_snapshots.origin`: `application` (removed with its last application) or `manual` (kept).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0031"
down_revision: Union[str, Sequence[str], None] = "0030"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "cv_snapshots",
        sa.Column("origin", sa.Text(), server_default=sa.text("'application'"), nullable=False),
    )
    op.create_check_constraint(
        "ck_cv_snapshots_origin", "cv_snapshots", "origin IN ('application', 'manual')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_cv_snapshots_origin", "cv_snapshots", type_="check")
    op.drop_column("cv_snapshots", "origin")
