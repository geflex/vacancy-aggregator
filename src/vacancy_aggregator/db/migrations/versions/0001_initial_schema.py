"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-10-23 20:23:03.273691

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table(
        "feed_views",
        sa.Column("feed_key", sa.Text(), nullable=False),
        sa.Column("last_viewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("feed_key"),
    )
    op.create_table(
        "sources",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("cursor", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_status", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "vacancy_groups",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("canonical_vacancy_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "exclusions",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("company", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_id", "external_id", name="uq_exclusions_source_external"),
    )
    op.create_table(
        "runs",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fetched", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("matched", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("updated", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("skipped", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("notify", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_runs_queued",
        "runs",
        ["status"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        "ix_runs_source_requested",
        "runs",
        ["source_id", sa.literal_column("requested_at DESC")],
        unique=False,
    )
    op.create_table(
        "vacancies",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description_text", sa.Text(), nullable=True),
        sa.Column("description_html", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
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
        sa.Column("is_archived", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("group_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "source_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "manual_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "metadata_origin",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("raw", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "effective_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            sa.Computed("source_metadata || manual_metadata", persisted=True),
            nullable=False,
        ),
        sa.Column(
            "effective_title",
            sa.Text(),
            sa.Computed("coalesce(manual_metadata ->> 'title', title)", persisted=True),
            nullable=False,
        ),
        sa.Column(
            "effective_description",
            sa.Text(),
            sa.Computed(
                "coalesce(manual_metadata ->> 'description_text', description_text, '')",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "setweight(to_tsvector('russian', coalesce(manual_metadata ->> 'title', title) || ' ' || coalesce((source_metadata || manual_metadata) ->> 'company', '')), 'A') || setweight(to_tsvector('english', coalesce(manual_metadata ->> 'title', title) || ' ' || coalesce((source_metadata || manual_metadata) ->> 'company', '')), 'A') || setweight(to_tsvector('russian', coalesce(manual_metadata ->> 'description_text', description_text, '')), 'B') || setweight(to_tsvector('english', coalesce(manual_metadata ->> 'description_text', description_text, '')), 'B')",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "similarity_text",
            sa.Text(),
            sa.Computed(
                "lower(coalesce(manual_metadata ->> 'title', title) || ' ' || left(coalesce(manual_metadata ->> 'description_text', description_text, ''), 3000))",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["group_id"], ["vacancy_groups.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_id", "external_id", name="uq_vacancies_source_external"),
    )
    op.create_index(
        "ix_vacancies_effective_metadata",
        "vacancies",
        ["effective_metadata"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"effective_metadata": "jsonb_path_ops"},
    )
    op.create_index("ix_vacancies_group_id", "vacancies", ["group_id"], unique=False)
    op.create_index(
        "ix_vacancies_published",
        "vacancies",
        [sa.literal_column("published_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_vacancies_search_vector",
        "vacancies",
        ["search_vector"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_vacancies_similarity_text",
        "vacancies",
        ["similarity_text"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"similarity_text": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_vacancies_source_published",
        "vacancies",
        ["source_id", sa.literal_column("published_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    # vacancy_groups <-> vacancies reference each other: add this FK once both tables exist.
    op.create_foreign_key(
        "fk_vacancy_groups_canonical",
        "vacancy_groups",
        "vacancies",
        ["canonical_vacancy_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("fk_vacancy_groups_canonical", "vacancy_groups", type_="foreignkey")
    op.drop_index("ix_vacancies_source_published", table_name="vacancies")
    op.drop_index(
        "ix_vacancies_similarity_text",
        table_name="vacancies",
        postgresql_using="gin",
        postgresql_ops={"similarity_text": "gin_trgm_ops"},
    )
    op.drop_index("ix_vacancies_search_vector", table_name="vacancies", postgresql_using="gin")
    op.drop_index("ix_vacancies_published", table_name="vacancies")
    op.drop_index("ix_vacancies_group_id", table_name="vacancies")
    op.drop_index(
        "ix_vacancies_effective_metadata",
        table_name="vacancies",
        postgresql_using="gin",
        postgresql_ops={"effective_metadata": "jsonb_path_ops"},
    )
    op.drop_table("vacancies")
    op.drop_index("ix_runs_source_requested", table_name="runs")
    op.drop_index(
        "ix_runs_queued", table_name="runs", postgresql_where=sa.text("status = 'queued'")
    )
    op.drop_table("runs")
    op.drop_table("exclusions")
    op.drop_table("vacancy_groups")
    op.drop_table("sources")
    op.drop_table("feed_views")
