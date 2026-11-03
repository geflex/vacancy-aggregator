"""Profile versions; snapshot bases; variants on a snapshot or a version (spec 017)

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-03 01:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0018"
down_revision: Union[str, Sequence[str], None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "cv_profile_versions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("document", postgresql.JSONB(), nullable=False),
        sa.Column("document_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_cv_profile_versions_document_hash", "cv_profile_versions", ["document_hash"]
    )
    # The current profile is the first version; its hash is the canonical one the app computes,
    # so an empty marker makes the app store a fresh version on first use.
    op.execute(
        "INSERT INTO cv_profile_versions (number, document, document_hash, created_at)"
        " SELECT version, document, '', updated_at FROM cv_profile"
    )
    op.add_column(
        "cv_snapshots",
        sa.Column(
            "profile_version_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_profile_versions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column("cv_snapshots", sa.Column("overrides", postgresql.JSONB(), nullable=True))
    op.add_column(
        "cv_variants",
        sa.Column(
            "parent_snapshot_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_snapshots.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "cv_variants",
        sa.Column(
            "profile_version_id",
            sa.BigInteger(),
            sa.ForeignKey("cv_profile_versions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_cv_variants_root_base",
        "cv_variants",
        "parent_id IS NULL OR (parent_snapshot_id IS NULL AND profile_version_id IS NULL)",
    )


def downgrade() -> None:
    """Downgrade schema: snapshot children and pinned variants lose their base."""
    op.drop_constraint("ck_cv_variants_root_base", "cv_variants", type_="check")
    op.drop_column("cv_variants", "profile_version_id")
    op.drop_column("cv_variants", "parent_snapshot_id")
    op.drop_column("cv_snapshots", "overrides")
    op.drop_column("cv_snapshots", "profile_version_id")
    op.drop_table("cv_profile_versions")
