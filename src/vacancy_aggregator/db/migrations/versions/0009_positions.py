"""positions: every vacancy has one, shared data and merged metadata on it (spec 006)

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-29 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: Union[str, Sequence[str], None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = postgresql.JSONB(astext_type=sa.Text())
# Effective and confirmed metadata of a vacancy (spec 001 §5.2, §5.3), title/description aside.
_EFFECTIVE = "(v.source_metadata || v.manual_metadata) - 'title' - 'description_text'"
_CONFIRMED = (
    "((v.source_metadata - ARRAY(SELECT o.key FROM jsonb_each_text(v.metadata_origin) AS o"
    " WHERE o.value = 'extracted')) || v.manual_metadata) - 'title' - 'description_text'"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("vacancy_groups", sa.Column("priority", sa.SmallInteger(), nullable=True))
    op.add_column(
        "vacancy_groups",
        sa.Column("notes", sa.Text(), server_default=sa.text("''"), nullable=False),
    )
    op.add_column(
        "vacancy_groups",
        sa.Column("hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    for name in ("resolutions", "metadata", "confirmed_metadata"):
        op.add_column(
            "vacancy_groups",
            sa.Column(name, _JSON, server_default=sa.text("'{}'::jsonb"), nullable=False),
        )
    op.add_column(
        "vacancy_groups",
        sa.Column("conflicts", _JSON, server_default=sa.text("'[]'::jsonb"), nullable=False),
    )
    op.add_column(
        "vacancy_groups",
        sa.Column("merged_stale", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    # Groups: canonical is a member; members share these values already (spec 002 §3 p.8).
    op.execute(
        """
        UPDATE vacancy_groups g SET canonical_vacancy_id =
            (SELECT min(v.id) FROM vacancies v WHERE v.group_id = g.id)
        WHERE canonical_vacancy_id IS NULL
           OR NOT EXISTS (SELECT 1 FROM vacancies v
                          WHERE v.id = g.canonical_vacancy_id AND v.group_id = g.id)
        """
    )
    op.execute("DELETE FROM vacancy_groups WHERE canonical_vacancy_id IS NULL")
    op.execute(
        f"""
        UPDATE vacancy_groups g
        SET priority = v.priority, notes = v.notes, hidden = v.hidden,
            metadata = {_EFFECTIVE}, confirmed_metadata = {_CONFIRMED}, merged_stale = true
        FROM vacancies v WHERE v.id = g.canonical_vacancy_id
        """
    )
    # A vacancy alone gets its own position; its metadata is recomputed too (empty values).
    op.execute(
        f"""
        WITH created AS (
            INSERT INTO vacancy_groups (canonical_vacancy_id, priority, notes, hidden, metadata,
                                        confirmed_metadata, merged_stale)
            SELECT v.id, v.priority, v.notes, v.hidden, {_EFFECTIVE}, {_CONFIRMED}, true
            FROM vacancies v WHERE v.group_id IS NULL
            RETURNING id, canonical_vacancy_id
        )
        UPDATE vacancies v SET group_id = created.id
        FROM created WHERE v.id = created.canonical_vacancy_id
        """
    )

    op.drop_constraint("vacancies_group_id_fkey", "vacancies", type_="foreignkey")
    op.create_foreign_key(
        "vacancies_group_id_fkey", "vacancies", "vacancy_groups", ["group_id"], ["id"]
    )
    op.alter_column("vacancies", "group_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_index("ix_vacancies_priority", table_name="vacancies")
    op.drop_constraint("ck_vacancies_priority", "vacancies", type_="check")
    op.drop_column("vacancies", "priority")
    op.drop_column("vacancies", "notes")
    op.drop_column("vacancies", "hidden")

    op.create_check_constraint(
        "ck_vacancy_groups_priority", "vacancy_groups", "priority BETWEEN 1 AND 5"
    )
    op.create_index(
        "ix_vacancy_groups_metadata",
        "vacancy_groups",
        ["metadata"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"metadata": "jsonb_path_ops"},
    )
    op.create_index(
        "ix_vacancy_groups_priority",
        "vacancy_groups",
        [sa.text("coalesce(priority, 0) DESC")],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column("vacancies", sa.Column("priority", sa.SmallInteger(), nullable=True))
    op.add_column(
        "vacancies", sa.Column("notes", sa.Text(), server_default=sa.text("''"), nullable=False)
    )
    op.add_column(
        "vacancies",
        sa.Column("hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.execute(
        """
        UPDATE vacancies v SET priority = g.priority, notes = g.notes, hidden = g.hidden
        FROM vacancy_groups g WHERE g.id = v.group_id
        """
    )
    op.alter_column("vacancies", "group_id", existing_type=sa.BigInteger(), nullable=True)
    op.drop_constraint("vacancies_group_id_fkey", "vacancies", type_="foreignkey")
    op.create_foreign_key(
        "vacancies_group_id_fkey",
        "vacancies",
        "vacancy_groups",
        ["group_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        """
        DELETE FROM vacancy_groups g
        WHERE (SELECT count(*) FROM vacancies v WHERE v.group_id = g.id) < 2
        """
    )
    op.create_check_constraint("ck_vacancies_priority", "vacancies", "priority BETWEEN 1 AND 5")
    op.create_index(
        "ix_vacancies_priority",
        "vacancies",
        [sa.text("coalesce(priority, 0) DESC"), sa.text("published_at DESC"), sa.text("id DESC")],
        unique=False,
    )
    op.drop_index("ix_vacancy_groups_priority", table_name="vacancy_groups")
    op.drop_index(
        "ix_vacancy_groups_metadata",
        table_name="vacancy_groups",
        postgresql_using="gin",
        postgresql_ops={"metadata": "jsonb_path_ops"},
    )
    op.drop_constraint("ck_vacancy_groups_priority", "vacancy_groups", type_="check")
    for name in (
        "merged_stale",
        "conflicts",
        "confirmed_metadata",
        "metadata",
        "resolutions",
        "hidden",
        "notes",
        "priority",
    ):
        op.drop_column("vacancy_groups", name)
