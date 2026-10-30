"""cv templates and sources of application snapshots (spec 010)

Revision ID: 0012
Revises: 0011
Create Date: 2026-10-30 16:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0012"
down_revision: Union[str, Sequence[str], None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "cv_templates",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("engine IN ('latex', 'html')", name="ck_cv_templates_engine"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.add_column("applications", sa.Column("resume_source_name", sa.Text(), nullable=True))
    op.add_column("applications", sa.Column("resume_source_type", sa.Text(), nullable=True))
    op.add_column("applications", sa.Column("resume_source_path", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("applications", "resume_source_path")
    op.drop_column("applications", "resume_source_type")
    op.drop_column("applications", "resume_source_name")
    op.drop_table("cv_templates")
