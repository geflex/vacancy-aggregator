"""metadata v2: experience -> experience_min (years), skills as objects

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-27 12:00:00

Rewrites `source_metadata` and `manual_metadata` (spec §5.2): `experience` strings with a leading
number (`3-6`, `6+`, `0`) become `experience_min` = that number; others stay as the extra field
`experience`, nothing is lost. A manual `experience: null` (explicit clearing) becomes
`experience_min: null`. String skills become `{"name": ...}`.
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = ("source_metadata", "manual_metadata")
_LEADING_NUMBER = r"'^\s*(\d+)'"


def upgrade() -> None:
    for col in COLUMNS:
        op.execute(
            f"""
            UPDATE vacancies
            SET {col} = ({col} - 'experience') || jsonb_build_object(
                'experience_min',
                CASE WHEN jsonb_typeof({col}->'experience') = 'null' THEN NULL
                     ELSE substring({col}->>'experience' from {_LEADING_NUMBER})::int END
            )
            WHERE {col} ? 'experience'
              AND (jsonb_typeof({col}->'experience') = 'null'
                   OR {col}->>'experience' ~ {_LEADING_NUMBER})
            """
        )
        op.execute(
            f"""
            UPDATE vacancies
            SET {col} = jsonb_set({col}, '{{skills}}', (
                SELECT coalesce(jsonb_agg(
                    CASE WHEN jsonb_typeof(e) = 'string' THEN jsonb_build_object('name', e #>> '{{}}')
                         ELSE e END
                ), '[]'::jsonb)
                FROM jsonb_array_elements({col}->'skills') AS e
            ))
            WHERE jsonb_typeof({col}->'skills') = 'array'
            """
        )
    op.execute(
        """
        UPDATE vacancies
        SET metadata_origin = (metadata_origin - 'experience')
            || jsonb_build_object('experience_min', metadata_origin->'experience')
        WHERE metadata_origin ? 'experience' AND source_metadata ? 'experience_min'
        """
    )


def downgrade() -> None:
    for col in COLUMNS:
        op.execute(
            f"""
            UPDATE vacancies
            SET {col} = ({col} - 'experience_min') || jsonb_build_object(
                'experience',
                CASE WHEN jsonb_typeof({col}->'experience_min') = 'null' THEN NULL
                     ELSE ({col}->>'experience_min') || '+' END
            )
            WHERE {col} ? 'experience_min'
            """
        )
        op.execute(
            f"""
            UPDATE vacancies
            SET {col} = jsonb_set({col}, '{{skills}}', (
                SELECT coalesce(jsonb_agg(
                    CASE WHEN jsonb_typeof(e) = 'object' THEN e->'name' ELSE e END
                ), '[]'::jsonb)
                FROM jsonb_array_elements({col}->'skills') AS e
            ))
            WHERE jsonb_typeof({col}->'skills') = 'array'
            """
        )
    op.execute(
        """
        UPDATE vacancies
        SET metadata_origin = (metadata_origin - 'experience_min')
            || jsonb_build_object('experience', metadata_origin->'experience_min')
        WHERE metadata_origin ? 'experience_min'
        """
    )
