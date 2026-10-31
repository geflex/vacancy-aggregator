"""cover-letter generations by LLM (spec 015 §5)

Revision ID: 0015
Revises: 0014
Create Date: 2026-10-31 23:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0015"
down_revision: Union[str, Sequence[str], None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "llm_generations",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("vacancy_id", sa.BigInteger(), nullable=True),
        sa.Column("cv_variant_id", sa.BigInteger(), nullable=True),
        sa.Column("resume_mode", sa.Text(), nullable=False),
        sa.Column("resume_filename", sa.Text(), nullable=True),
        sa.Column("resume_sha256", sa.Text(), nullable=True),
        sa.Column("preset_id", sa.Text(), nullable=True),
        sa.Column("provider_id", sa.Text(), nullable=False),
        sa.Column("protocol", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("system_prompt", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("user_prompt", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("lang", sa.Text(), nullable=False),
        sa.Column("output", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("rating", sa.SmallInteger(), nullable=True),
        sa.Column("note", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("applied", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="llm_generations_rating"),
        sa.ForeignKeyConstraint(["cv_variant_id"], ["cv_variants.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["vacancy_id"], ["vacancies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_llm_generations_created_at", "llm_generations", [sa.text("created_at DESC")]
    )
    op.create_index(
        "ix_llm_generations_vacancy", "llm_generations", ["vacancy_id", sa.text("created_at DESC")]
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_llm_generations_vacancy", table_name="llm_generations")
    op.drop_index("ix_llm_generations_created_at", table_name="llm_generations")
    op.drop_table("llm_generations")
