"""Interview prep (spec 026 §7.1): the tokens and the time of every question

Revision ID: 0033
Revises: 0032
Create Date: 2026-11-15 12:00:00.000000

`interview_answers.usage` — `{ask, grade | dont_know: {input, output, ms, tries}}`; questions
asked before it keep null.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0033"
down_revision: Union[str, Sequence[str], None] = "0032"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("interview_answers", sa.Column("usage", postgresql.JSONB(astext_type=sa.Text())))


def downgrade() -> None:
    op.drop_column("interview_answers", "usage")
