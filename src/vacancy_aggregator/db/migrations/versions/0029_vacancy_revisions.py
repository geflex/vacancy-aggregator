"""History of a vacancy on the platform (spec 028): revisions, the last input data, no tg.views

Revision ID: 0029
Revises: 0028
Create Date: 2026-11-14 18:00:00.000000

`vacancy_revisions` — changes of the platform's data (§3.4); `vacancy_inputs` — the last input
data of a vacancy, compressed (§3.5). `tg.views` is no longer collected (§3.1): it grew on every
re-read post and made it «updated»; the stored values are dropped. Not restored on downgrade.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0029"
down_revision: Union[str, Sequence[str], None] = "0028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "vacancy_revisions",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("vacancy_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("edited", sa.Boolean(), nullable=False),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["vacancy_id"], ["vacancies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_vacancy_revisions_vacancy",
        "vacancy_revisions",
        ["vacancy_id", sa.text("changed_at DESC")],
    )
    op.create_index(
        "ix_vacancy_revisions_edited",
        "vacancy_revisions",
        ["changed_at"],
        postgresql_where=sa.text("edited"),
    )
    op.create_table(
        "vacancy_inputs",
        sa.Column("vacancy_id", sa.BigInteger(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("card_title", sa.Text(), nullable=True),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(["vacancy_id"], ["vacancies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("vacancy_id"),
    )
    op.execute(
        "UPDATE vacancies SET source_metadata = source_metadata - 'tg.views',"
        " metadata_origin = metadata_origin - 'tg.views'"
        " WHERE source_metadata ? 'tg.views' OR metadata_origin ? 'tg.views'"
    )


def downgrade() -> None:
    op.drop_table("vacancy_inputs")
    op.drop_index("ix_vacancy_revisions_edited", table_name="vacancy_revisions")
    op.drop_index("ix_vacancy_revisions_vacancy", table_name="vacancy_revisions")
    op.drop_table("vacancy_revisions")
