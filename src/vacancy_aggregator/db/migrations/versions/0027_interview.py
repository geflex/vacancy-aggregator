"""Interview preparation (spec 026): sessions, answers, topic statistics; schema `langgraph`

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-12 12:00:00.000000

The schema `langgraph` holds the LangGraph checkpointer's tables. They are created by the
library's own migrations (`AsyncPostgresSaver.setup()`), which `va db upgrade` runs after alembic;
here only the schema is made.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0027"
down_revision: Union[str, Sequence[str], None] = "0026"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ts(name: str, nullable: bool = False) -> sa.Column:
    if nullable:
        return sa.Column(name, sa.DateTime(timezone=True), nullable=True)
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _jsonb(name: str, default: str, nullable: bool = False) -> sa.Column:
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text(f"'{default}'::jsonb") if default else None,
        nullable=nullable,
    )


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS langgraph")
    op.create_table(
        "interview_sessions",
        sa.Column("id", sa.BigInteger(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        _ts("finished_at", nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("vacancy_id", sa.BigInteger(), nullable=True),
        sa.Column("vacancy_title", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("profile_context", sa.Text(), nullable=False),
        sa.Column("questions", sa.Integer(), nullable=False),
        _jsonb("topics", "[]"),
        _jsonb("context", "{}"),
        sa.Column("preset_id", sa.Text(), nullable=True),
        sa.Column("provider_id", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        _jsonb("params", "{}"),
        _jsonb("prompts", "{}"),
        sa.Column("status", sa.Text(), server_default=sa.text("'active'"), nullable=False),
        _jsonb("tokens", "{}"),
        _jsonb("summary", "", nullable=True),
        sa.CheckConstraint("kind IN ('vacancy', 'review')", name="ck_interview_sessions_kind"),
        sa.CheckConstraint("mode IN ('train', 'exam')", name="ck_interview_sessions_mode"),
        sa.CheckConstraint(
            "profile_context IN ('none', 'years', 'full')",
            name="ck_interview_sessions_profile_context",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'done', 'stopped', 'abandoned')",
            name="ck_interview_sessions_status",
        ),
        sa.ForeignKeyConstraint(["vacancy_id"], ["vacancies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_interview_sessions_created_at",
        "interview_sessions",
        [sa.text("created_at DESC")],
    )
    op.create_index(op.f("ix_interview_sessions_vacancy_id"), "interview_sessions", ["vacancy_id"])
    op.create_table(
        "interview_answers",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("subtopic", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("difficulty", sa.SmallInteger(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("score", sa.SmallInteger(), nullable=True),
        sa.Column("correct", sa.Text(), server_default=sa.text("''"), nullable=False),
        _jsonb("missing", "[]"),
        sa.Column("reference", sa.Text(), server_default=sa.text("''"), nullable=False),
        _ts("asked_at"),
        _ts("answered_at", nullable=True),
        sa.Column("wrong_grade", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("wrong_comment", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.CheckConstraint("score BETWEEN 0 AND 4", name="ck_interview_answers_score"),
        sa.CheckConstraint("difficulty BETWEEN 1 AND 5", name="ck_interview_answers_difficulty"),
        sa.ForeignKeyConstraint(["session_id"], ["interview_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "n", name="uq_interview_answers_session_n"),
    )
    op.create_index("ix_interview_answers_topic", "interview_answers", ["topic"])
    op.create_table(
        "interview_topics",
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("answers", sa.Integer(), nullable=False),
        sa.Column("dont_know", sa.Integer(), nullable=False),
        sa.Column("avg_score", sa.REAL(), nullable=False),
        sa.Column("last_difficulty", sa.SmallInteger(), nullable=False),
        sa.Column("box", sa.SmallInteger(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("topic"),
    )


def downgrade() -> None:
    op.drop_table("interview_topics")
    op.drop_index("ix_interview_answers_topic", table_name="interview_answers")
    op.drop_table("interview_answers")
    op.drop_index(op.f("ix_interview_sessions_vacancy_id"), table_name="interview_sessions")
    op.drop_index("ix_interview_sessions_created_at", table_name="interview_sessions")
    op.drop_table("interview_sessions")
    op.execute("DROP SCHEMA IF EXISTS langgraph CASCADE")
