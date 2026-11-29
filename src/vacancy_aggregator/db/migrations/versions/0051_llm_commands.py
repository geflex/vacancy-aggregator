"""LLM commands instead of presets

Revision ID: 0051
Revises: 0050
Create Date: 2026-11-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0051"
down_revision: str | Sequence[str] | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the command id to the LLM records and the model choice to the chat (spec 055 §9).

    The old `preset_id` columns stay: rows made before the migration keep them and the UI shows
    them as «старый пресет».
    """
    for table in (
        "cv_adaptations",
        "llm_generations",
        "analyst_runs",
        "interview_sessions",
    ):
        op.add_column(table, sa.Column("command_id", sa.Text(), nullable=True))
    op.add_column("chat_threads", sa.Column("provider_id", sa.Text(), nullable=True))
    op.add_column("chat_threads", sa.Column("model", sa.Text(), nullable=True))


def downgrade() -> None:
    """Drop the columns added by the migration."""
    op.drop_column("chat_threads", "model")
    op.drop_column("chat_threads", "provider_id")
    for table in (
        "interview_sessions",
        "analyst_runs",
        "llm_generations",
        "cv_adaptations",
    ):
        op.drop_column(table, "command_id")
