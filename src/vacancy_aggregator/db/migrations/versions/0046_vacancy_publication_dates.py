"""vacancy publication dates (spec 048 §3)

Revision ID: 0046
Revises: 0045
Create Date: 2026-11-25 20:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0046"
down_revision: Union[str, Sequence[str], None] = "0045"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The platform's dates ever seen at the vacancy: the stored one and both sides of every
# `published_at` revision (spec 028 §3.1). LEAST/GREATEST ignore NULLs, so empty values pass.
_BACKFILL = """
UPDATE vacancies AS v
SET first_published_at = d.first_at,
    last_published_at = d.last_at
FROM (
    SELECT vv.id,
           LEAST(
               vv.published_at,
               (SELECT min(LEAST(
                           (r.changes->'published_at'->>'old')::timestamptz,
                           (r.changes->'published_at'->>'new')::timestamptz))
                FROM vacancy_revisions AS r
                WHERE r.vacancy_id = vv.id AND r.changes ? 'published_at')
           ) AS first_at,
           GREATEST(
               vv.published_at,
               (SELECT max(GREATEST(
                           (r.changes->'published_at'->>'old')::timestamptz,
                           (r.changes->'published_at'->>'new')::timestamptz))
                FROM vacancy_revisions AS r
                WHERE r.vacancy_id = vv.id AND r.changes ? 'published_at')
           ) AS last_at
    FROM vacancies AS vv
) AS d
WHERE v.id = d.id
"""


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "vacancies", sa.Column("first_published_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "vacancies", sa.Column("last_published_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(_BACKFILL)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("vacancies", "last_published_at")
    op.drop_column("vacancies", "first_published_at")
