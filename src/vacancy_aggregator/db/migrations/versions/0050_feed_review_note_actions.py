"""feed review note actions

Revision ID: 0050
Revises: c01e6273a30d
Create Date: 2026-11-29

The note of a hide/priority/delete proposal becomes an action of its own (spec 054 §4.3): the
existing pending actions are split, applied and rejected ones are left as they are.
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0050"
down_revision: Union[str, Sequence[str], None] = "c01e6273a30d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Split the note of pending hide/priority/delete actions into a note action."""
    op.execute(
        """
        INSERT INTO feed_review_actions (run_id, item_id, kind, payload, before, status, auto)
        SELECT
            a.run_id,
            a.item_id,
            'note',
            jsonb_build_object('note', a.payload->>'note'),
            jsonb_build_object('notes', COALESCE(a.before->'notes', '""'::jsonb)),
            'pending',
            false
        FROM feed_review_actions a
        WHERE a.status = 'pending'
          AND a.kind IN ('hide', 'priority', 'delete')
          AND COALESCE(a.payload->>'note', '') <> ''
          AND NOT EXISTS (
              SELECT 1
              FROM feed_review_actions n
              WHERE n.item_id = a.item_id
                AND n.kind = 'note'
                AND n.status = 'pending'
          )
        """
    )
    op.execute(
        """
        UPDATE feed_review_actions
        SET payload = payload - 'note'
        WHERE status = 'pending'
          AND kind IN ('hide', 'priority', 'delete')
          AND payload ? 'note'
        """
    )


def downgrade() -> None:
    """Put the note back into its hide/priority/delete action and drop the paired note actions."""
    op.execute(
        """
        UPDATE feed_review_actions h
        SET payload = h.payload || jsonb_build_object('note', n.payload->>'note')
        FROM feed_review_actions n
        WHERE h.item_id = n.item_id
          AND h.kind IN ('hide', 'priority', 'delete')
          AND h.status = 'pending'
          AND n.kind = 'note'
          AND n.status = 'pending'
          AND n.payload ? 'note'
          AND NOT h.payload ? 'note'
        """
    )
    op.execute(
        """
        DELETE FROM feed_review_actions n
        USING feed_review_actions h
        WHERE h.item_id = n.item_id
          AND h.kind IN ('hide', 'priority', 'delete')
          AND h.status = 'pending'
          AND n.kind = 'note'
          AND n.status = 'pending'
          AND h.payload ? 'note'
        """
    )
