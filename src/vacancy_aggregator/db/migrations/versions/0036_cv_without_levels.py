"""Resumes without levels (spec 031 §7): no level at snapshots, files and TeX documents

Revision ID: 0036
Revises: 0035
Create Date: 2026-11-16 12:00:00.000000

A file's level goes to its note («Уровень: senior»). The documents of the profile, its versions,
the variants and the snapshot bases are rewritten by the start step (spec 031 §5.3), not here.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0036"
down_revision: Union[str, Sequence[str], None] = "0035"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("cv_snapshots", "cv_files", "cv_documents")


def upgrade() -> None:
    op.execute(
        """
        UPDATE cv_files
        SET note = CASE
            WHEN btrim(note) = '' THEN 'Уровень: ' || level
            ELSE rtrim(note) || E'\\n' || 'Уровень: ' || level
        END
        WHERE level IN ('junior', 'middle', 'senior', 'lead')
        """
    )
    for table in TABLES:
        op.drop_column(table, "level")


def downgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("level", sa.Text(), nullable=True))
