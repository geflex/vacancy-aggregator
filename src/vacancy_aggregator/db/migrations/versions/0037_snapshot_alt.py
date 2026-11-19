"""The second language of a resume snapshot (spec 033 §4.3)

Revision ID: 0037
Revises: 0036
Create Date: 2026-11-19 00:00:00.000000

`cv_snapshots.alt`: the same resume in the other language, whole — its PDF, source, Markdown and
text. NULL — a one-language snapshot (a TeX document, or one made before this spec).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0037"
down_revision: Union[str, Sequence[str], None] = "0036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cv_snapshots", sa.Column("alt", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("cv_snapshots", "alt")
