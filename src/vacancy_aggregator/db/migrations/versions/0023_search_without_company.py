"""Full-text search without the company (spec 001 §8.2, B73)

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-06 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0023"
down_revision: Union[str, Sequence[str], None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TITLE = "coalesce(manual_metadata ->> 'title', title)"
_DESCRIPTION = "coalesce(manual_metadata ->> 'description_text', description_text, '')"
_HEAD_WITH_COMPANY = (
    f"{_TITLE} || ' ' || coalesce((source_metadata || manual_metadata) ->> 'company', '')"
)


def _vector(head: str) -> str:
    return (
        f"setweight(to_tsvector('russian', {head}), 'A')"
        f" || setweight(to_tsvector('english', {head}), 'A')"
        f" || setweight(to_tsvector('russian', {_DESCRIPTION}), 'B')"
        f" || setweight(to_tsvector('english', {_DESCRIPTION}), 'B')"
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        f"ALTER TABLE vacancies ALTER COLUMN search_vector SET EXPRESSION AS ({_vector(_TITLE)})"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "ALTER TABLE vacancies ALTER COLUMN search_vector"
        f" SET EXPRESSION AS ({_vector(_HEAD_WITH_COMPANY)})"
    )
