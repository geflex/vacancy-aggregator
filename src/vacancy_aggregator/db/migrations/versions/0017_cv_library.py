"""CV library: snapshots and files (spec 016)

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-01 12:00:00.000000

Existing applications are moved into the library by the API on start (spec 016 §3.4, §4.2):
that needs the resume renderer and the skill registry, which a migration has not.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0017"
down_revision: Union[str, Sequence[str], None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "cv_snapshots",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "cv_variant_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_variants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("lang", sa.Text(), nullable=True),
        sa.Column("level", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=True),
        sa.Column("pdf_name", sa.Text(), nullable=False),
        sa.Column("pdf_path", sa.Text(), nullable=False),
        sa.Column("pdf_size", sa.Integer(), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=True),
        sa.Column("source_type", sa.Text(), nullable=True),
        sa.Column("source_path", sa.Text(), nullable=True),
        sa.Column("markdown", sa.Text(), nullable=True),
        sa.Column("plain_text", sa.Text(), nullable=True),
        sa.Column("resolved", postgresql.JSONB(), nullable=True),
        sa.Column("experience", postgresql.JSONB(), nullable=True),
        sa.Column("errors", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("warnings", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "has_extra_skills", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        *_timestamps(),
    )
    op.create_index(
        "ix_cv_snapshots_variant_hash", "cv_snapshots", ["cv_variant_id", "content_hash"]
    )
    op.create_table(
        "cv_files",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=True),
        sa.Column("level", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("origin IN ('application', 'upload')", name="ck_cv_files_origin"),
    )
    op.create_index("ix_cv_files_sha256", "cv_files", ["sha256"])
    op.add_column(
        "applications",
        sa.Column(
            "cv_snapshot_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "applications",
        sa.Column(
            "cv_file_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_files.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_applications_cv_snapshot_id", "applications", ["cv_snapshot_id"])
    op.create_index("ix_applications_cv_file_id", "applications", ["cv_file_id"])


def downgrade() -> None:
    """Downgrade schema: the library is dropped; applications keep their own files."""
    op.drop_index("ix_applications_cv_file_id", "applications")
    op.drop_index("ix_applications_cv_snapshot_id", "applications")
    op.drop_column("applications", "cv_file_id")
    op.drop_column("applications", "cv_snapshot_id")
    op.drop_table("cv_files")
    op.drop_table("cv_snapshots")
