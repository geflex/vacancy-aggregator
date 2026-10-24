"""vacancy lsh

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-24 13:25:20.832533

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "vacancy_lsh",
        sa.Column("vacancy_id", sa.BigInteger(), nullable=False),
        sa.Column("band", sa.SmallInteger(), nullable=False),
        sa.Column("hash", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["vacancy_id"], ["vacancies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("vacancy_id", "band"),
    )
    op.create_index("ix_vacancy_lsh_band_hash", "vacancy_lsh", ["band", "hash"], unique=False)

    # Backfill bands for vacancies collected before this migration.
    from vacancy_aggregator.similarity.minhash import band_rows

    conn = op.get_bind()
    lsh = sa.table("vacancy_lsh", sa.column("vacancy_id"), sa.column("band"), sa.column("hash"))
    for vacancy_id, text in conn.execute(sa.text("SELECT id, similarity_text FROM vacancies")):
        rows = band_rows(vacancy_id, text)
        if rows:
            conn.execute(sa.insert(lsh), rows)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_vacancy_lsh_band_hash", table_name="vacancy_lsh")
    op.drop_table("vacancy_lsh")
