"""SQLAlchemy models (plan §3).

Generated columns mirror the SQL in the initial migration. A generated column cannot reference
another generated column, so effective-value expressions are repeated in each of them.
"""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ColumnElement,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    or_,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# --- generated-column expressions (keep in sync with the migration) ---------------------------

EFFECTIVE_METADATA_SQL = "source_metadata || manual_metadata"
EFFECTIVE_TITLE_SQL = "coalesce(manual_metadata ->> 'title', title)"
EFFECTIVE_DESCRIPTION_SQL = "coalesce(manual_metadata ->> 'description_text', description_text, '')"
# The company's raw value: the vacancy's effective one, the position's merged one (spec 021).
COMPANY_OF_VACANCY_SQL = "effective_metadata ->> 'company'"
COMPANY_OF_GROUP_SQL = "metadata ->> 'company'"
# Search: the title has weight A, the description — B; `q_in` filters by them (spec §8.2, B73).
SEARCH_VECTOR_SQL = (
    f"setweight(to_tsvector('russian', {EFFECTIVE_TITLE_SQL}), 'A')"
    f" || setweight(to_tsvector('english', {EFFECTIVE_TITLE_SQL}), 'A')"
    f" || setweight(to_tsvector('russian', {EFFECTIVE_DESCRIPTION_SQL}), 'B')"
    f" || setweight(to_tsvector('english', {EFFECTIVE_DESCRIPTION_SQL}), 'B')"
)
SIMILARITY_TEXT_SQL = (
    f"lower({EFFECTIVE_TITLE_SQL} || ' ' || left({EFFECTIVE_DESCRIPTION_SQL}, 3000))"
)
COMPANY_NORM_SQL = f"va_company_norm({EFFECTIVE_METADATA_SQL} ->> 'company')"


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, datetime: DateTime(timezone=True)}  # noqa: RUF012


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    platform: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    cursor: Mapped[dict[str, Any] | None]
    last_run_at: Mapped[datetime | None]
    last_run_status: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class VacancyGroup(Base):
    """A position: one or more vacancies of the same job (spec 006 §2)."""

    __tablename__ = "vacancy_groups"
    __table_args__ = (
        Index(
            "ix_vacancy_groups_metadata",
            "metadata",
            postgresql_using="gin",
            postgresql_ops={"metadata": "jsonb_path_ops"},
        ),
        Index("ix_vacancy_groups_priority", text("coalesce(priority, 0) DESC")),
        Index("ix_vacancy_groups_company_norm", text(f"va_company_norm({COMPANY_OF_GROUP_SQL})")),
        CheckConstraint("priority BETWEEN 1 AND 5", name="ck_vacancy_groups_priority"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    canonical_vacancy_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "vacancies.id", ondelete="SET NULL", use_alter=True, name="fk_vacancy_groups_canonical"
        )
    )
    created_at: Mapped[datetime] = _now()
    # User's own data (spec 002 §2, 006 §2): never written by collectors.
    priority: Mapped[int | None] = mapped_column(SmallInteger)  # 1..5, higher is more important
    notes: Mapped[str] = mapped_column(Text, server_default=text("''"))
    hidden: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # When it was hidden; None while not hidden (spec 014 §5, «Скрыто»).
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Spec 029: why it was hidden, the employer's values of the watched fields then
    # ({vacancy_id: {field: value}}; None — not hidden), and the return when they changed.
    hide_reasons: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    hide_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    returned_changes: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # Hidden by the collector for its language (spec 030 §7), not by the user.
    hidden_auto: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Spec 006 §3: {field: {"from": vacancy_id} | {"value": ...}} and the merged metadata.
    resolutions: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    # `metadata` is reserved by the declarative base: the attribute is `merged`.
    merged: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    confirmed_metadata: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    conflicts: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    merged_stale: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))

    canonical: Mapped["Vacancy | None"] = relationship(
        foreign_keys=[canonical_vacancy_id], post_update=True
    )


class Vacancy(Base):
    __tablename__ = "vacancies"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_vacancies_source_external"),
        Index("ix_vacancies_search_vector", "search_vector", postgresql_using="gin"),
        Index(
            "ix_vacancies_effective_metadata",
            "effective_metadata",
            postgresql_using="gin",
            postgresql_ops={"effective_metadata": "jsonb_path_ops"},
        ),
        Index(
            "ix_vacancies_similarity_text",
            "similarity_text",
            postgresql_using="gin",
            postgresql_ops={"similarity_text": "gin_trgm_ops"},
        ),
        Index(
            "ix_vacancies_source_published", "source_id", text("published_at DESC"), text("id DESC")
        ),
        Index("ix_vacancies_published", text("published_at DESC"), text("id DESC")),
        # Rechecking due vacancies of a source by their own links (spec 036 §4.3).
        Index("ix_vacancies_source_checked", "source_id", "checked_at"),
        # The company the vacancy belongs to (spec 021, plan §1).
        Index("ix_vacancies_company_norm", "company_norm"),
        Index("ix_vacancies_group_id", "group_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"))
    creation_method: Mapped[Literal["manual", "by_link", "collected"]] = mapped_column(
        Text, server_default="collected"
    )
    external_id: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description_text: Mapped[str | None] = mapped_column(Text)
    description_html: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None]
    # Spec 048 §3.1: the earliest and latest platform publication date ever seen at the vacancy.
    # Derived data: they never make the vacancy «updated» on their own (not `_CONTENT_FIELDS`).
    first_published_at: Mapped[datetime | None]
    last_published_at: Mapped[datetime | None]
    first_seen_at: Mapped[datetime] = _now()
    last_seen_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    is_archived: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Spec 036 §5: consecutive checks that did not confirm the vacancy, and the last such check.
    misses: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    checked_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)
    partially_fetched: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False
    )
    # Every vacancy has a position (spec 006 §2); a new one gets its own on flush.
    group_id: Mapped[int] = mapped_column(ForeignKey("vacancy_groups.id"))
    # Spec 004: stored similar pairs were computed with these settings (None: not computed).
    similar_threshold: Mapped[float | None] = mapped_column(REAL)
    similar_limit: Mapped[int | None] = mapped_column(SmallInteger)
    # An unconfirmed auto link, its score and its position's shared data before it.
    link_pending: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    link_score: Mapped[float | None] = mapped_column(REAL)
    pre_link: Mapped[dict[str, Any] | None]
    # Spec 005: the platform vacancy the data comes from (a link in the post); null: own data.
    followed_url: Mapped[str | None] = mapped_column(Text)

    # Platform data (rewritten on every run) vs manual overrides (never touched by collectors).
    source_metadata: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    manual_metadata: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    metadata_origin: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    # Spec 047 §6.1: the values the hand fill replaced ({field: {value, origin}}).
    filled_previous: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    raw: Mapped[dict[str, Any] | None]
    # Spec 007: the platform's own skill names (before normalization; null: none) and the
    # version of the dictionaries the metadata was extracted with — skills and specializations
    # registries, spec 013 (null: to re-extract).
    platform_skills: Mapped[list[str] | None] = mapped_column(JSONB)
    skills_version: Mapped[str | None] = mapped_column(Text)

    effective_metadata: Mapped[dict[str, Any]] = mapped_column(
        Computed(EFFECTIVE_METADATA_SQL, persisted=True)
    )
    effective_title: Mapped[str] = mapped_column(
        Text, Computed(EFFECTIVE_TITLE_SQL, persisted=True)
    )
    effective_description: Mapped[str] = mapped_column(
        Text, Computed(EFFECTIVE_DESCRIPTION_SQL, persisted=True)
    )
    search_vector: Mapped[Any] = mapped_column(
        TSVECTOR, Computed(SEARCH_VECTOR_SQL, persisted=True)
    )
    similarity_text: Mapped[str] = mapped_column(
        Text, Computed(SIMILARITY_TEXT_SQL, persisted=True)
    )
    company_norm: Mapped[str | None] = mapped_column(
        Text, Computed(COMPANY_NORM_SQL, persisted=True)
    )

    group: Mapped[VacancyGroup] = relationship(foreign_keys=[group_id])


class VacancyRevision(Base):
    """A change of the platform's data of a vacancy (spec 028 §3.4): `changes` holds
    `{field: {"old", "new"}}` of the changed fields only."""

    __tablename__ = "vacancy_revisions"
    __table_args__ = (
        Index("ix_vacancy_revisions_vacancy", "vacancy_id", text("changed_at DESC")),
        Index("ix_vacancy_revisions_edited", "changed_at", postgresql_where=text("edited")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"))
    changed_at: Mapped[datetime] = _now()
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(Text)  # collect | refresh | by_link | closed
    # An edit by the employer: more than `is_archived` / `published_at` changed (§2).
    edited: Mapped[bool] = mapped_column(Boolean)
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB)


class VacancyInput(Base):
    """The last input data of a vacancy (spec 028 §3.5): zlib-compressed JSON, apart from the
    vacancy so the feed never reads it. `gone_at`: the platform said the vacancy is gone since."""

    __tablename__ = "vacancy_inputs"

    vacancy_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True
    )
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    gone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The card's title in the search when last opened from it (§3.6): a changed one is due.
    card_title: Mapped[str | None] = mapped_column(Text)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class VacancyLsh(Base):
    """MinHash LSH bands of `similarity_text` (similarity.minhash)."""

    __tablename__ = "vacancy_lsh"
    __table_args__ = (Index("ix_vacancy_lsh_band_hash", "band", "hash"),)

    vacancy_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True
    )
    band: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    hash: Mapped[int] = mapped_column(BigInteger)


class VacancySimilarity(Base):
    """Stored similar pairs, both directions (spec 004 §2)."""

    __tablename__ = "vacancy_similarity"
    __table_args__ = (Index("ix_vacancy_similarity_other", "other_id"),)

    vacancy_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True
    )
    other_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True
    )
    score: Mapped[float] = mapped_column(REAL)


class LinkRejection(Base):
    """Pairs never auto-linked again (spec 004 §3.4), both directions."""

    __tablename__ = "link_rejections"
    __table_args__ = (Index("ix_link_rejections_other", "other_id"),)

    vacancy_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True
    )
    other_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True
    )


class DedupState(Base):
    """Settings the last auto-linking pass ran with (spec 004 §3.5); a single row."""

    __tablename__ = "dedup_state"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    auto_link_threshold: Mapped[float | None] = mapped_column(REAL)
    same_company_only: Mapped[bool] = mapped_column(Boolean)
    applied_at: Mapped[datetime] = _now()


class SettingHistory(Base):
    """Values of a setting by day (spec 014 §2.1): the value on day D is the row with the latest
    `day <= D`; the first row has `date.min`."""

    __tablename__ = "setting_history"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    value: Mapped[int] = mapped_column(Integer)


class Application(Base):
    """The user's application to a vacancy, at most one per vacancy (spec 002 §2)."""

    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(
            "stage IN ('applied', 'screening', 'technical', 'final', 'other')",
            name="ck_applications_stage",
        ),
        CheckConstraint(
            "outcome IN ('ignored', 'rejected', 'offer')", name="ck_applications_outcome"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), unique=True
    )
    applied_at: Mapped[datetime] = _now()
    stage: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(Text)
    cover_letter: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # Resume file in VA_DATA_DIR/uploads/<resume_path>.
    resume_name: Mapped[str] = mapped_column(Text)
    resume_type: Mapped[str] = mapped_column(Text)
    resume_size: Mapped[int] = mapped_column(Integer)
    resume_path: Mapped[str] = mapped_column(Text)
    # The source the snapshot's PDF was built from, next to it (spec 010 §4); None for a file.
    resume_source_name: Mapped[str | None] = mapped_column(Text)
    resume_source_type: Mapped[str | None] = mapped_column(Text)
    resume_source_path: Mapped[str | None] = mapped_column(Text)
    # The resume variant the file is a snapshot of (spec 009 §7).
    cv_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_variants.id", ondelete="SET NULL")
    )
    # The library item the resume is (spec 016 §3, §4): a snapshot or a file.
    cv_snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_snapshots.id", ondelete="SET NULL"), index=True
    )
    cv_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_files.id", ondelete="SET NULL"), index=True
    )


class ApplicationEvent(Base):
    """Timeline of an application: applied, stage and outcome changes (spec 002 §3)."""

    __tablename__ = "application_events"
    __table_args__ = (Index("ix_application_events_application", "application_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = _now()
    kind: Mapped[str] = mapped_column(Text)  # applied | stage | outcome
    from_value: Mapped[str | None] = mapped_column(Text)
    to_value: Mapped[str | None] = mapped_column(Text)
    comment: Mapped[str] = mapped_column(Text, server_default=text("''"))


class Exclusion(Base):
    """Deleted vacancy: skipped by collectors until removed from this list (spec §5.4)."""

    __tablename__ = "exclusions"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_exclusions_source_external"),
        CheckConstraint("reason IN ('manual', 'language')", name="ck_exclusions_reason"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"))
    external_id: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    deleted_at: Mapped[datetime] = _now()
    # manual: deleted by the user; language: a new one not in an allowed language (spec 030 §8).
    reason: Mapped[str] = mapped_column(Text, server_default=text("'manual'"))


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_source_requested", "source_id", text("requested_at DESC")),
        Index("ix_runs_queued", "status", postgresql_where=text("status = 'queued'")),
        # Spec 040 §4.3, §7: the notifications still to be delivered and the runs to recover.
        Index(
            "ix_runs_pending_notify",
            "finished_at",
            postgresql_where=text("notified_at IS NULL AND notify AND finished_at IS NOT NULL"),
        ),
        Index(
            "ix_runs_recovery",
            "interrupted_at",
            postgresql_where=text("interrupted_at IS NOT NULL AND recovery_of_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"))
    batch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    trigger: Mapped[str] = mapped_column(Text)  # schedule | manual | cli | refresh | add_by_link
    status: Mapped[str] = mapped_column(Text)  # queued | running | success | partial | failed
    requested_at: Mapped[datetime] = _now()
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    fetched: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    partially_fetched: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    matched: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    created: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    updated: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    skipped: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # New vacancies hidden / excluded for their language (spec 030 §7, §8).
    hidden_language: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    deleted_language: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    notify: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # A refresh of one vacancy (spec §8.3): not a run of the source's schedule.
    vacancy_id: Mapped[int | None] = mapped_column(ForeignKey("vacancies.id", ondelete="SET NULL"))
    # Spec 023: adding a vacancy by a link (no vacancy until it is loaded), and the source whose
    # settings it is loaded with (§4.1; null: the default one).
    link: Mapped[str | None] = mapped_column(Text)
    link_source: Mapped[str | None] = mapped_column(Text)
    # Spec 040: the notification flow handled this run (sent or deliberately skipped).
    notified_at: Mapped[datetime | None]
    # Spec 040 §5.1: the process died or the shutdown grace ran out (`status` is failed).
    interrupted_at: Mapped[datetime | None]
    # Spec 040 §5.2: the recovery run continuing this interrupted one.
    recovery_of_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    # Spec 040 §5.3: the last saved result (a batch, a rechecked vacancy); a live run without
    # progress for `worker.stall_timeout_s` cancels itself.
    progress_at: Mapped[datetime | None]

    @classmethod
    def one_vacancy(cls) -> ColumnElement[bool]:
        """A run of one vacancy (a refresh, an addition by a link), not of the source."""
        return or_(cls.vacancy_id.is_not(None), cls.link.is_not(None))


class RunVacancy(Base):
    """A vacancy a run saw as new, updated or returned: the snapshot of the run's lists.

    Saved in the run's final transaction (spec 039 §4); the filters sets and the skill match are
    not stored: they are computed at render time from `vacancy_id`.
    """

    __tablename__ = "run_vacancies"
    __table_args__ = (
        UniqueConstraint("run_id", "vacancy_id", name="uq_run_vacancies_run_vacancy"),
        Index("ix_run_vacancies_run_position", "run_id", "position"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    # Null after the vacancy itself was deleted: the snapshot stays (spec 039 §4.1).
    vacancy_id: Mapped[int | None] = mapped_column(ForeignKey("vacancies.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(Text)
    salary: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None]
    first_seen_at: Mapped[datetime | None]
    changed_at: Mapped[datetime | None]
    is_new: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    is_updated: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    is_returned: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    auto_linked: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    position: Mapped[int] = mapped_column(Integer)


class NotificationDigestState(Base):
    """The digest's last successful send (spec 039 §6)."""

    __tablename__ = "notification_digest_state"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    last_sent_at: Mapped[datetime | None]


class FeedView(Base):
    """Last time a feed was opened, for "new" badges (spec §8.1)."""

    __tablename__ = "feed_views"

    feed_key: Mapped[str] = mapped_column(Text, primary_key=True)  # all | source:<id>
    last_viewed_at: Mapped[datetime]


class SavedFilter(Base):
    """A named feed state: the URL query without the source (spec §8.2, B58)."""

    __tablename__ = "saved_filters"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    query: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class ExternalCv(Base):
    __tablename__ = "external_cv"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    platform: Mapped[str] = mapped_column(Text)
    link: Mapped[str] = mapped_column(Text)
    variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_variants.id", ondelete="RESTRICT")
    )
    snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_snapshots.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class CvProfile(Base):
    """The resume profile, one document (spec 009 §3, §9); created empty on first read."""

    __tablename__ = "cv_profile"
    __table_args__ = (CheckConstraint("id = 1", name="ck_cv_profile_single"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    document: Mapped[dict[str, Any]] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    updated_at: Mapped[datetime] = _now()


class CvTemplate(Base):
    """An own resume template (spec 010 §3); the built-in ones ship with the package."""

    __tablename__ = "cv_templates"
    __table_args__ = (
        CheckConstraint(
            "engine IN ('latex', 'html', 'markdown', 'text')", name="ck_cv_templates_engine"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    engine: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = _now()


class CvProfileVersion(Base):
    """An unchangeable copy of the profile document as saved (spec 017 §3)."""

    __tablename__ = "cv_profile_versions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    number: Mapped[int] = mapped_column(Integer)  # the profile's `version` when saved
    document: Mapped[dict[str, Any]] = mapped_column(JSONB)
    document_hash: Mapped[str] = mapped_column(Text, index=True)
    # A rollback: the number of the version it restored; not a FK, that one may be gone (spec 024).
    restored_from: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _now()


class CvVariant(Base):
    """A resume variant: overrides over its parent, a snapshot or the profile (spec 009 §4,
    017 §5); a root may be pinned to a profile version."""

    __tablename__ = "cv_variants"
    specializations: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    __table_args__ = (
        CheckConstraint(
            "parent_id IS NULL OR (parent_snapshot_id IS NULL AND profile_version_id IS NULL)",
            name="ck_cv_variants_root_base",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("cv_variants.id", ondelete="RESTRICT"))
    vacancy_id: Mapped[int | None] = mapped_column(
        ForeignKey("vacancies.id", ondelete="SET NULL"), index=True
    )
    overrides: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # Only at the root of a chain (spec 017 §5.3): a snapshot it inherits from, a pinned version.
    parent_snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_snapshots.id", ondelete="RESTRICT")
    )
    profile_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_profile_versions.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class CvAdaptation(Base):
    """One tailoring of a variant to its vacancy by LLM (spec 037 §6): the input as sent,
    suggestions with the user's decisions, tokens."""

    __tablename__ = "cv_adaptations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'pending', 'applied', 'rejected', 'error', 'superseded')",
            name="ck_cv_adaptations_status",
        ),
        Index(
            "ix_cv_adaptations_variant_created",
            "variant_id",
            text("created_at DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = _now()
    variant_id: Mapped[int] = mapped_column(ForeignKey("cv_variants.id", ondelete="CASCADE"))
    vacancy_id: Mapped[int | None] = mapped_column(ForeignKey("vacancies.id", ondelete="SET NULL"))
    lang: Mapped[str] = mapped_column(Text)
    # Spec 055: the command; `preset_id` stays for rows made before it.
    command_id: Mapped[str | None] = mapped_column(Text)
    preset_id: Mapped[str | None] = mapped_column(Text)
    provider_id: Mapped[str] = mapped_column(Text)
    protocol: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    system_prompt: Mapped[str] = mapped_column(Text, server_default=text("''"))
    user_prompt: Mapped[str] = mapped_column(Text, server_default=text("''"))
    base_hash: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    # Suggestions with their decisions and the discarded ones with the reasons (spec 037 §6).
    suggestions: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    warnings: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CvSnapshot(Base):
    """An unchangeable copy of a resume, made by an application or by hand (spec 016 §3)."""

    __tablename__ = "cv_snapshots"
    specializations: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    __table_args__ = (
        Index("ix_cv_snapshots_variant_hash", "cv_variant_id", "content_hash"),
        Index("ix_cv_snapshots_document_hash", "document_id", "content_hash"),
        CheckConstraint(
            "cv_variant_id IS NULL OR document_id IS NULL", name="ck_cv_snapshots_one_origin"
        ),
        CheckConstraint("origin IN ('application', 'manual')", name="ck_cv_snapshots_origin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    cv_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_variants.id", ondelete="SET NULL")
    )
    lang: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(Text)
    # Files in VA_DATA_DIR/uploads/, shared with the applications that use the snapshot.
    pdf_name: Mapped[str] = mapped_column(Text)
    pdf_path: Mapped[str] = mapped_column(Text)
    pdf_size: Mapped[int] = mapped_column(Integer)
    source_name: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str | None] = mapped_column(Text)
    source_path: Mapped[str | None] = mapped_column(Text)
    markdown: Mapped[str | None] = mapped_column(Text)
    plain_text: Mapped[str | None] = mapped_column(Text)
    # The second language, whole (spec 033 §4.3): `lang`, pdf/source names, paths and sizes,
    # `markdown`, `plain_text`. None — a one-language snapshot (documents, old snapshots).
    alt: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    resolved: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    experience: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    errors: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    warnings: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # The base (spec 017 §4): the profile version and the variant's merged overrides.
    profile_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_profile_versions.id", ondelete="RESTRICT")
    )
    overrides: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # A snapshot of a TeX document (spec 020 §6) has no variant, base, Markdown or resolved CV.
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_documents.id", ondelete="SET NULL")
    )
    # `manual` — taken without an application, never removed automatically (spec 016 §3.2).
    origin: Mapped[str] = mapped_column(Text, server_default=text("'application'"))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class CvDocument(Base):
    """A hand-edited LaTeX resume (spec 020): built like a variant, not tied to the profile."""

    __tablename__ = "cv_documents"
    specializations: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    __table_args__ = (
        CheckConstraint(
            "source_variant_id IS NULL OR source_snapshot_id IS NULL",
            name="ck_cv_documents_one_source",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    initial_body: Mapped[str] = mapped_column(Text)  # the text it was created with (backlog B57)
    lang: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    vacancy_id: Mapped[int | None] = mapped_column(
        ForeignKey("vacancies.id", ondelete="SET NULL"), index=True
    )
    source_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_variants.id", ondelete="SET NULL")
    )
    source_snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_snapshots.id", ondelete="SET NULL")
    )
    experience: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # The last build of the saved text (§4.1): none — not built yet.
    build_ok: Mapped[bool | None] = mapped_column(Boolean)
    build_pages: Mapped[int | None] = mapped_column(Integer)
    build_error: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class CvFile(Base):
    """An uploaded resume file in the library (spec 016 §4)."""

    __tablename__ = "cv_files"
    specializations: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    __table_args__ = (
        CheckConstraint("origin IN ('application', 'upload')", name="ck_cv_files_origin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text, index=True)
    lang: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    origin: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class LlmGeneration(Base):
    """One cover-letter generation with its whole input and parameters (spec 015 §5.1)."""

    __tablename__ = "llm_generations"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="llm_generations_rating"),
        Index("ix_llm_generations_created_at", text("created_at DESC")),
        Index("ix_llm_generations_vacancy", "vacancy_id", text("created_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = _now()
    vacancy_id: Mapped[int | None] = mapped_column(ForeignKey("vacancies.id", ondelete="SET NULL"))
    cv_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_variants.id", ondelete="SET NULL")
    )
    resume_mode: Mapped[str] = mapped_column(Text)  # variant | text | pdf | snapshot
    resume_filename: Mapped[str | None] = mapped_column(Text)
    resume_sha256: Mapped[str | None] = mapped_column(Text)
    # Spec 055: the command; `preset_id` stays for rows made before it.
    command_id: Mapped[str | None] = mapped_column(Text)
    preset_id: Mapped[str | None] = mapped_column(Text)
    # The prompt library's id at the moment of the call (spec 050 §5); no FK: the prompt may go.
    prompt_id: Mapped[str | None] = mapped_column(Text)
    provider_id: Mapped[str] = mapped_column(Text)
    protocol: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    system_prompt: Mapped[str] = mapped_column(Text, server_default=text("''"))
    user_prompt: Mapped[str] = mapped_column(Text, server_default=text("''"))
    lang: Mapped[str] = mapped_column(Text)
    output: Mapped[str] = mapped_column(Text, server_default=text("''"))
    status: Mapped[str] = mapped_column(Text)  # running | done | stopped | error
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    applied: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class AnalystRun(Base):
    """One question to the analyst with every attempt, the result and the tokens (spec 025 §8)."""

    __tablename__ = "analyst_runs"
    __table_args__ = (Index("ix_analyst_runs_created_at", text("created_at DESC")),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = _now()
    question: Mapped[str] = mapped_column(Text)
    # Spec 055: the command; `preset_id` stays for rows made before it.
    command_id: Mapped[str | None] = mapped_column(Text)
    preset_id: Mapped[str | None] = mapped_column(Text)
    provider_id: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # The system prompt of each LLM step as sent (the schema description apart).
    prompts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # [{n, sql, reasoning, error, rows, empty}]
    attempts: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # [{n, before_attempt, dictionary, query, total, rows, error}] (spec 025 §4.2)
    lookups: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    sql: Mapped[str | None] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # {columns, rows, truncated}
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)  # running | done | no_answer | stopped | error
    error: Mapped[str | None] = mapped_column(Text)
    # step → {input, output}
    tokens: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    wrong: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    wrong_comment: Mapped[str] = mapped_column(Text, server_default=text("''"))


class InterviewSession(Base):
    """A session of interview preparation (spec 026 §7): the graph's state is in the
    checkpointer (schema `langgraph`), what the session came to — here."""

    __tablename__ = "interview_sessions"
    __table_args__ = (
        CheckConstraint("kind IN ('vacancy', 'review')", name="ck_interview_sessions_kind"),
        CheckConstraint("mode IN ('train', 'exam')", name="ck_interview_sessions_mode"),
        CheckConstraint(
            "profile_context IN ('none', 'years', 'full')",
            name="ck_interview_sessions_profile_context",
        ),
        CheckConstraint(
            "status IN ('active', 'done', 'stopped', 'abandoned')",
            name="ck_interview_sessions_status",
        ),
        Index("ix_interview_sessions_created_at", text("created_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(Text)
    vacancy_id: Mapped[int | None] = mapped_column(
        ForeignKey("vacancies.id", ondelete="SET NULL"), index=True
    )
    vacancy_title: Mapped[str] = mapped_column(Text, server_default=text("''"))
    mode: Mapped[str] = mapped_column(Text)
    profile_context: Mapped[str] = mapped_column(Text)
    questions: Mapped[int] = mapped_column(Integer)  # planned
    # [{topic, weight, difficulty, due}] in the order of priority (§3)
    topics: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # What the prompts get besides the question (§4.1), fixed when the session is made:
    # {vacancy: text | null, experience: {topic: text}, history: {topic: [subtopic]}}
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # Spec 055: the command; `preset_id` stays for rows made before it.
    command_id: Mapped[str | None] = mapped_column(Text)
    preset_id: Mapped[str | None] = mapped_column(Text)
    provider_id: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    prompts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    # step → {input, output}
    tokens: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # {topics: [{topic, answers, avg_score, difficulty, dont_know, due_at}], reason}
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class InterviewAnswer(Base):
    """A question of a session and the answer to it; no `answered_at` — the question waits."""

    __tablename__ = "interview_answers"
    __table_args__ = (
        UniqueConstraint("session_id", "n", name="uq_interview_answers_session_n"),
        CheckConstraint("score BETWEEN 0 AND 4", name="ck_interview_answers_score"),
        CheckConstraint("difficulty BETWEEN 1 AND 5", name="ck_interview_answers_difficulty"),
        Index("ix_interview_answers_topic", "topic"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"))
    n: Mapped[int] = mapped_column(Integer)
    topic: Mapped[str] = mapped_column(Text)
    subtopic: Mapped[str] = mapped_column(Text, server_default=text("''"))
    difficulty: Mapped[int] = mapped_column(SmallInteger)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text)  # None — «Не знаю» or not answered yet
    score: Mapped[int | None] = mapped_column(SmallInteger)
    correct: Mapped[str] = mapped_column(Text, server_default=text("''"))
    missing: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    reference: Mapped[str] = mapped_column(Text, server_default=text("''"))
    asked_at: Mapped[datetime] = _now()
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wrong_grade: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    wrong_comment: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # {ask, grade | dont_know: {input, output, ms, tries}} (spec 026 §7.1); None — asked before it
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class InterviewTopic(Base):
    """A topic's statistics over finished sessions (spec 026 §3.4): recomputed from the answers,
    never edited by hand."""

    __tablename__ = "interview_topics"

    topic: Mapped[str] = mapped_column(Text, primary_key=True)  # the skill's canonical name
    answers: Mapped[int] = mapped_column(Integer)
    dont_know: Mapped[int] = mapped_column(Integer)
    avg_score: Mapped[float] = mapped_column(REAL)  # over the last `window` answers
    last_difficulty: Mapped[int] = mapped_column(SmallInteger)
    box: Mapped[int] = mapped_column(SmallInteger)  # Leitner, 1…len(intervals)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = _now()


class Company(Base):
    """A company of the registry (spec 021 §2): its canonical name and the user's notes."""

    __tablename__ = "companies"
    __table_args__ = (Index("uq_companies_name", text("lower(name)"), unique=True),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text, server_default=text("''"))
    created_at: Mapped[datetime] = _now()


class CompanyName(Base):
    """One spelling of a company (spec 021 §2). `norm` is `va_company_norm(name)`: vacancies
    belong to the company of the name with their company's norm (plan §1)."""

    __tablename__ = "company_names"
    __table_args__ = (
        CheckConstraint("origin IN ('auto', 'manual')", name="ck_company_names_origin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(Text)
    norm: Mapped[str] = mapped_column(Text, unique=True)
    key: Mapped[str] = mapped_column(Text, index=True)
    origin: Mapped[str] = mapped_column(Text)  # auto | manual
    created_at: Mapped[datetime] = _now()


class CompanyDistinctPair(Base):
    """Two companies the user marked different: not offered as duplicates (spec 021 §3.2)."""

    __tablename__ = "company_distinct_pairs"
    __table_args__ = (CheckConstraint("a_id < b_id", name="ck_company_distinct_pairs_order"),)

    a_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True
    )
    b_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = _now()


class UserLlmContext(Base):
    """The user's memory and extra profile facts (spec 053 §5): one row, created on first read."""

    __tablename__ = "user_llm_context"
    __table_args__ = (CheckConstraint("id = 1", name="ck_user_llm_context_single"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    memory: Mapped[str] = mapped_column(Text, server_default=text("''"))
    memory_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    profile_extra: Mapped[str] = mapped_column(Text, server_default=text("''"))
    usage: Mapped[dict[str, Any]] = mapped_column(
        server_default=text(
            """'{"chats": true, "cover_letter": true, "tailor": true, "interview": true}'::jsonb"""
        )
    )
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    updated_at: Mapped[datetime] = _now()


class ChatThread(Base):
    """One chat of a vacancy (spec 045 §8.1): its chosen resume and preset, the active branch."""

    __tablename__ = "chat_threads"
    __table_args__ = (
        Index("ix_chat_threads_vacancy_updated", "vacancy_id", text("updated_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    vacancy_id: Mapped[int | None] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text, server_default=text("'Новый чат'"))
    cv_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_variants.id", ondelete="SET NULL")
    )
    # The vacancy a general chat puts into its context (spec 051 §4); always null for a chat of a
    # vacancy, whose `vacancy_id` is both the owner and the context.
    context_vacancy_id: Mapped[int | None] = mapped_column(
        ForeignKey("vacancies.id", ondelete="SET NULL")
    )
    # The free chat's model choice (spec 055 §7.2); `preset_id` stays for old chats.
    provider_id: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    preset_id: Mapped[str | None] = mapped_column(Text)
    # The active leaf; no FK: the message is checked on read and fixed if it is gone.
    current_leaf_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class ChatMessage(Base):
    """One message of a chat (spec 045 §8.1); versions are siblings with the same parent."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant', 'note')", name="ck_chat_messages_role"),
        CheckConstraint(
            "kind IN ('text', 'clear', 'help', 'cover_letter', 'tailor', 'interview', "
            "'feed_review', 'memory', 'profile_extra')",
            name="ck_chat_messages_kind",
        ),
        CheckConstraint(
            "status IN ('done', 'running', 'stopped', 'error')", name="ck_chat_messages_status"
        ),
        Index("ix_chat_messages_thread_created", "thread_id", text("created_at")),
        Index("ix_chat_messages_parent", "parent_id"),
        Index("ix_chat_messages_thread_kind", "thread_id", "kind"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("chat_threads.id", ondelete="CASCADE"))
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text, server_default=text("''"))
    command_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'done'"))
    error: Mapped[str | None] = mapped_column(Text)
    preset_id: Mapped[str | None] = mapped_column(Text)
    provider_id: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    system_prompt: Mapped[str] = mapped_column(Text, server_default=text("''"))
    context: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    artifact: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _now()


class FeedReviewRun(Base):
    """One feed review run over a feed snapshot (spec 052 §4.1)."""

    __tablename__ = "feed_review_runs"
    __table_args__ = (Index("ix_feed_review_runs_status", "status"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("chat_threads.id", ondelete="CASCADE"))
    command_id: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    model: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cached_input_tokens: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FeedReviewItem(Base):
    """One position of a run (spec 052 §4.2)."""

    __tablename__ = "feed_review_items"
    __table_args__ = (
        UniqueConstraint("run_id", "position_id", name="uq_feed_review_items_run_position"),
        Index("ix_feed_review_items_run_state", "run_id", "state"),
        Index("ix_feed_review_items_position", "position_id"),
        Index("ix_feed_review_items_target", "run_id", "target_vacancy_id"),
    )
    # updated_at обновляется на стороне БД: RETURNING при UPDATE, чтобы после flush поле
    # было загружено (иначе асинхронное чтение пункта в ответе роута падает с MissingGreenlet).
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("feed_review_runs.id", ondelete="CASCADE"))
    position_id: Mapped[int] = mapped_column(ForeignKey("vacancy_groups.id", ondelete="CASCADE"))
    target_vacancy_id: Mapped[int | None] = mapped_column(
        ForeignKey("vacancies.id", ondelete="SET NULL")
    )
    target_reason: Mapped[str] = mapped_column(Text, server_default=text("'canonical'"))
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    state: Mapped[str] = mapped_column(Text, server_default=text("'new'"))
    waiting_for: Mapped[str | None] = mapped_column(Text)
    waiting_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    triage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decision: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    cv_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_variants.id", ondelete="SET NULL")
    )
    adaptation_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_adaptations.id", ondelete="SET NULL")
    )
    generation_id: Mapped[int | None] = mapped_column(
        ForeignKey("llm_generations.id", ondelete="SET NULL")
    )
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cached_input_tokens: Mapped[int | None] = mapped_column(Integer)
    system_prompt: Mapped[str | None] = mapped_column(Text)
    context: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class FeedReviewAction(Base):
    """A proposed action of a run (spec 052 §4.3)."""

    __tablename__ = "feed_review_actions"
    __table_args__ = (
        Index("ix_feed_review_actions_item_status", "item_id", "status"),
        Index("ix_feed_review_actions_run_status", "run_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("feed_review_runs.id", ondelete="CASCADE"))
    item_id: Mapped[int] = mapped_column(ForeignKey("feed_review_items.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    auto: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    error: Mapped[str | None] = mapped_column(Text)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class FeedReviewMark(Base):
    """The review mark of a position, independent of the run (spec 052 §4.4)."""

    __tablename__ = "feed_review_marks"

    position_id: Mapped[int] = mapped_column(
        ForeignKey("vacancy_groups.id", ondelete="CASCADE"), primary_key=True
    )
    last_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("feed_review_runs.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime] = _now()
    fingerprint: Mapped[str] = mapped_column(Text)


class CoverLetterDraft(Base):
    """The current letter draft of a vacancy (spec 046 §4): one row, shared with the chat."""

    __tablename__ = "cover_letter_drafts"
    __table_args__ = (
        CheckConstraint("lang IN ('ru', 'en')", name="ck_cover_letter_drafts_lang"),
        CheckConstraint(
            "source IN ('manual', 'generation', 'chat')", name="ck_cover_letter_drafts_source"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), unique=True
    )
    text: Mapped[str] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(Text)
    cv_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_variants.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(Text)
    generation_id: Mapped[int | None] = mapped_column(
        ForeignKey("llm_generations.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
