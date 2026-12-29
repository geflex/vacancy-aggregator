"""Keep the creation method independent of feed membership (060)."""

import sqlalchemy as sa
from alembic import op

revision = "0055"
down_revision = "0054"


def upgrade() -> None:
    op.add_column(
        "vacancies",
        sa.Column("creation_method", sa.Text(), nullable=False, server_default="collected"),
    )
    op.execute("""
        UPDATE vacancies SET creation_method =
            CASE WHEN raw->'by_link'->>'link' IS NOT NULL THEN 'by_link' ELSE 'manual' END
        WHERE source_id = 'manual'
    """)
    op.execute("UPDATE sources SET name = 'Другой источник' WHERE id = 'manual'")


def downgrade() -> None:
    op.execute("UPDATE sources SET name = 'Вручную' WHERE id = 'manual'")
    op.drop_column("vacancies", "creation_method")
