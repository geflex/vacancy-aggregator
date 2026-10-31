"""Markdown and TXT resume templates (spec 010 §4.1)

Revision ID: 0016
Revises: 0015
Create Date: 2026-10-31 23:30:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0016"
down_revision: Union[str, Sequence[str], None] = "0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint("ck_cv_templates_engine", "cv_templates", type_="check")
    op.create_check_constraint(
        "ck_cv_templates_engine", "cv_templates", "engine IN ('latex', 'html', 'markdown', 'text')"
    )


def downgrade() -> None:
    """Downgrade schema: Markdown and TXT templates are dropped."""
    op.execute("DELETE FROM cv_templates WHERE engine IN ('markdown', 'text')")
    op.drop_constraint("ck_cv_templates_engine", "cv_templates", type_="check")
    op.create_check_constraint(
        "ck_cv_templates_engine", "cv_templates", "engine IN ('latex', 'html')"
    )
