"""TeX documents; snapshots of documents (spec 020)

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-04 22:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0019"
down_revision: Union[str, Sequence[str], None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "cv_documents",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("initial_body", sa.Text(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=True),
        sa.Column("level", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "vacancy_id",
            sa.BigInteger(),
            sa.ForeignKey("vacancies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "source_variant_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_variants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "source_snapshot_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "experience",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("build_ok", sa.Boolean(), nullable=True),
        sa.Column("build_pages", sa.Integer(), nullable=True),
        sa.Column("build_error", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "source_variant_id IS NULL OR source_snapshot_id IS NULL",
            name="ck_cv_documents_one_source",
        ),
    )
    op.create_index("ix_cv_documents_vacancy_id", "cv_documents", ["vacancy_id"])
    op.add_column(
        "cv_snapshots",
        sa.Column(
            "document_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_cv_snapshots_document_hash", "cv_snapshots", ["document_id", "content_hash"]
    )
    op.create_check_constraint(
        "ck_cv_snapshots_one_origin",
        "cv_snapshots",
        "cv_variant_id IS NULL OR document_id IS NULL",
    )


def downgrade() -> None:
    """Downgrade schema: documents and the snapshots' link to them are dropped."""
    op.drop_constraint("ck_cv_snapshots_one_origin", "cv_snapshots", type_="check")
    op.drop_index("ix_cv_snapshots_document_hash", table_name="cv_snapshots")
    op.drop_column("cv_snapshots", "document_id")
    op.drop_index("ix_cv_documents_vacancy_id", table_name="cv_documents")
    op.drop_table("cv_documents")
