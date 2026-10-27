"""duplicate groups share priority, notes and hidden (spec 002 §3 p.8)

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-27 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Align the members of existing groups like linking does (groups.link)."""
    op.execute(
        r"""
        WITH notes AS (  -- distinct non-empty notes of a group, the canonical's first
            SELECT group_id, btrim(notes) AS text,
                   min(CASE WHEN v.id = g.canonical_vacancy_id THEN 0 ELSE v.id END) AS position
            FROM vacancies v JOIN vacancy_groups g ON g.id = v.group_id
            WHERE btrim(notes) <> ''
            GROUP BY group_id, btrim(notes)
        ), shared AS (
            SELECT v.group_id, max(v.priority) AS priority, bool_or(v.hidden) AS hidden,
                   coalesce((SELECT string_agg(n.text, E'\n\n---\n\n' ORDER BY n.position)
                             FROM notes n WHERE n.group_id = v.group_id), '') AS notes
            FROM vacancies v
            WHERE v.group_id IS NOT NULL
            GROUP BY v.group_id
        )
        UPDATE vacancies v
        SET priority = s.priority, hidden = s.hidden, notes = s.notes
        FROM shared s
        WHERE v.group_id = s.group_id
        """
    )


def downgrade() -> None:
    """Nothing to undo: the members keep the aligned values."""
