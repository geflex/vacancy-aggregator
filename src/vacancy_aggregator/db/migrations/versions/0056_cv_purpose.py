"""Resume notes and specializations (061)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0056"
down_revision = "0055"

_TABLES = ("cv_variants", "cv_snapshots", "cv_documents", "cv_files")
_NEW_NOTES = ("cv_variants", "cv_snapshots")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table, sa.Column("specializations", JSONB(), nullable=False, server_default="[]")
        )
    for table in _NEW_NOTES:
        op.add_column(table, sa.Column("note", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    for table in _NEW_NOTES:
        op.drop_column(table, "note")
    for table in _TABLES:
        op.drop_column(table, "specializations")
