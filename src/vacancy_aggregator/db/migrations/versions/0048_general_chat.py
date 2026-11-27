"""general chat: the context vacancy (spec 051 §4)

Revision ID: 0048
Revises: 0047
Create Date: 2026-11-27 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0048"
down_revision: Union[str, Sequence[str], None] = "0047"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("chat_threads", sa.Column("context_vacancy_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "chat_threads_context_vacancy_id_fkey",
        "chat_threads",
        "vacancies",
        ["context_vacancy_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("chat_threads_context_vacancy_id_fkey", "chat_threads", type_="foreignkey")
    op.drop_column("chat_threads", "context_vacancy_id")
