"""recheck and archive (spec 036)

Revision ID: 0038
Revises: 0037
Create Date: 2026-11-23 01:19:22.703284

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0038"
down_revision: Union[str, Sequence[str], None] = "0037"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "vacancies",
        sa.Column("misses", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("vacancies", sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_vacancies_source_checked", "vacancies", ["source_id", "checked_at"], unique=False
    )
    # The last fetch is the best guess of the last successful check (spec 036 §6.2).
    op.execute(
        """
        UPDATE vacancies AS v
        SET checked_at = i.fetched_at
        FROM vacancy_inputs AS i
        WHERE i.vacancy_id = v.id
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_vacancies_source_checked", table_name="vacancies")
    op.drop_column("vacancies", "checked_at")
    op.drop_column("vacancies", "misses")
