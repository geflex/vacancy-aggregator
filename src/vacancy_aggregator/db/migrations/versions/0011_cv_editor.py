"""cv editor: profile, variants, application snapshots (spec 009)

Revision ID: 0011
Revises: 0010
Create Date: 2026-10-30 05:52:58.563318

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0011"
down_revision: Union[str, Sequence[str], None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "cv_profile",
        sa.Column("id", sa.SmallInteger(), nullable=False),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name="ck_cv_profile_single"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "cv_variants",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("parent_id", sa.BigInteger(), nullable=True),
        sa.Column("vacancy_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "overrides",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["parent_id"], ["cv_variants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["vacancy_id"], ["vacancies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_cv_variants_vacancy_id"), "cv_variants", ["vacancy_id"], unique=False)
    op.add_column("applications", sa.Column("cv_variant_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_applications_cv_variant",
        "applications",
        "cv_variants",
        ["cv_variant_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("fk_applications_cv_variant", "applications", type_="foreignkey")
    op.drop_column("applications", "cv_variant_id")
    op.drop_index(op.f("ix_cv_variants_vacancy_id"), table_name="cv_variants")
    op.drop_table("cv_variants")
    op.drop_table("cv_profile")
