"""skills registry (spec 007)

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-29 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "0010"
down_revision: Union[str, Sequence[str], None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "vacancies",
        sa.Column("platform_skills", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("vacancies", sa.Column("skills_version", sa.Text(), nullable=True))
    # Skill names stored so far are the platforms' own; skills_version stays null: the worker
    # re-extracts every vacancy with the registry.
    op.execute(
        """
        UPDATE vacancies
        SET platform_skills = jsonb_path_query_array(source_metadata -> 'skills', '$[*].name')
        WHERE jsonb_typeof(source_metadata -> 'skills') = 'array'
          AND jsonb_array_length(source_metadata -> 'skills') > 0
          AND metadata_origin ->> 'skills' IS DISTINCT FROM 'extracted'
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("vacancies", "skills_version")
    op.drop_column("vacancies", "platform_skills")
