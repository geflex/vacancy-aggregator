"""Applications to vacancies: stages, outcomes, timeline, resume files (spec 002)."""

import contextlib
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from vacancy_aggregator.db.models import (
    Application,
    ApplicationEvent,
    CvDocument,
    CvFile,
    CvSnapshot,
    CvVariant,
    Vacancy,
)

# Single catalog of values and their labels; the UI builds its controls from it, so a new level
# (e.g. priority 4) is one line here (spec 002 §2).
PRIORITY_LEVELS = {5: "высокий", 3: "средний", 1: "низкий"}
STAGES = {
    "applied": "откликнулся",
    "screening": "скрининг",
    "technical": "техническое",
    "final": "финалка",
    "other": "другой этап",
}
OUTCOMES = {"ignored": "игнор", "rejected": "отказ", "offer": "оффер"}

RESUME_EXTENSIONS = {".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt", ".md"}
RESUME_MAX_BYTES = 10 * 1024 * 1024
ALREADY_APPLIED = "на вакансию или её дубль уже есть отклик"


class ApplicationError(Exception):
    """A rule of spec 002 §3 is broken; `status` is the HTTP status for the API."""

    def __init__(self, status: int, message: str) -> None:
        self.status = status
        super().__init__(message)


def _required(comment: str, what: str) -> str:
    comment = comment.strip()
    if not comment:
        raise ApplicationError(422, f"{what} обязателен")
    return comment


async def get_application(session: AsyncSession, vacancy_id: int) -> Application | None:
    """The application of the vacancy or of its duplicate group (spec 002 §3 p.8)."""
    owner = aliased(Vacancy)
    group_id = select(Vacancy.group_id).where(Vacancy.id == vacancy_id).scalar_subquery()
    return await session.scalar(
        select(Application)
        .join(owner, owner.id == Application.vacancy_id)
        .where(or_(owner.id == vacancy_id, owner.group_id == group_id))
        .order_by(Application.applied_at, Application.id)
        .limit(1)
    )


async def _existing(session: AsyncSession, vacancy_id: int) -> Application:
    application = await get_application(session, vacancy_id)
    if application is None:
        raise ApplicationError(409, "на вакансию ещё нет отклика")
    return application


async def events(session: AsyncSession, application_id: int) -> list[ApplicationEvent]:
    return list(
        await session.scalars(
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id == application_id)
            .order_by(ApplicationEvent.id)
        )
    )


@dataclass(frozen=True)
class StoredFile:
    name: str
    content_type: str
    size: int
    path: str  # relative to the uploads dir


@dataclass
class Released:
    """What deleted applications let go of: their files and library items (spec 016 §10)."""

    paths: list[str] = field(default_factory=list)
    snapshot_ids: set[int] = field(default_factory=set)
    file_ids: set[int] = field(default_factory=set)
    count: int = 0  # applications

    def add(self, application: Application) -> None:
        self.count += 1
        self.paths += [p for p in (application.resume_path, application.resume_source_path) if p]
        if application.cv_snapshot_id is not None:
            self.snapshot_ids.add(application.cv_snapshot_id)
        if application.cv_file_id is not None:
            self.file_ids.add(application.cv_file_id)


class ResumeStore:
    """Resume files in `VA_DATA_DIR/uploads/` under random names (spec 002 §3 p.6)."""

    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir / "uploads"

    def path(self, relative: str) -> Path:
        return self.root / relative

    async def save(self, name: str, content_type: str, chunks: AsyncIterator[bytes]) -> StoredFile:
        ext = Path(name).suffix.lower()
        if ext not in RESUME_EXTENSIONS:
            allowed = ", ".join(sorted(e.lstrip(".").upper() for e in RESUME_EXTENSIONS))
            raise ApplicationError(422, f"резюме: допустимые форматы — {allowed}")
        self.root.mkdir(parents=True, exist_ok=True)
        relative = f"{uuid.uuid4().hex}{ext}"
        target = self.path(relative)
        size = 0
        try:
            with target.open("wb") as f:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > RESUME_MAX_BYTES:
                        raise ApplicationError(422, "резюме: файл больше 10 МБ")
                    f.write(chunk)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        if size == 0:
            target.unlink(missing_ok=True)
            raise ApplicationError(422, "резюме: пустой файл")
        return StoredFile(name=Path(name).name, content_type=content_type, size=size, path=relative)

    async def save_bytes(self, name: str, content_type: str, content: bytes) -> StoredFile:
        """A file the app made itself (a snapshot's PDF or source): no format or size checks."""
        self.root.mkdir(parents=True, exist_ok=True)
        relative = f"{uuid.uuid4().hex}{Path(name).suffix.lower()}"
        self.path(relative).write_bytes(content)
        return StoredFile(
            name=Path(name).name, content_type=content_type, size=len(content), path=relative
        )

    def delete(self, relative: str) -> None:
        with contextlib.suppress(OSError):
            self.path(relative).unlink(missing_ok=True)


async def apply(
    session: AsyncSession,
    vacancy_id: int,
    resume: StoredFile,
    cover_letter: str,
    cv_variant_id: int | None = None,
    source: StoredFile | None = None,
    *,
    cv_snapshot_id: int | None = None,
    cv_file_id: int | None = None,
) -> Application:
    """`source` — what a variant's snapshot was built from (spec 010 §4); the resume is a
    library item, a snapshot or a file (spec 016)."""
    if await get_application(session, vacancy_id) is not None:
        raise ApplicationError(409, ALREADY_APPLIED)
    application = Application(
        vacancy_id=vacancy_id,
        stage="applied",
        cover_letter=cover_letter.strip(),
        resume_name=resume.name,
        resume_type=resume.content_type,
        resume_size=resume.size,
        resume_path=resume.path,
        resume_source_name=source.name if source else None,
        resume_source_type=source.content_type if source else None,
        resume_source_path=source.path if source else None,
        cv_variant_id=cv_variant_id,
        cv_snapshot_id=cv_snapshot_id,
        cv_file_id=cv_file_id,
    )
    session.add(application)
    await session.flush()
    session.add(ApplicationEvent(application_id=application.id, kind="applied", to_value="applied"))
    await session.flush()
    return application


async def set_stage(session: AsyncSession, vacancy_id: int, stage: str, comment: str) -> None:
    """Any transition, back and forth, always with a comment (spec 002 §3 p.2, p.10)."""
    if stage not in STAGES:
        raise ApplicationError(422, f"неизвестный этап {stage!r}")
    application = await _existing(session, vacancy_id)
    comment = _required(comment, "комментарий")
    if stage == application.stage:
        raise ApplicationError(422, "вакансия уже на этом этапе")
    session.add(
        ApplicationEvent(
            application_id=application.id,
            kind="stage",
            from_value=application.stage,
            to_value=stage,
            comment=comment,
        )
    )
    application.stage = stage
    await session.flush()


async def set_outcome(
    session: AsyncSession, vacancy_id: int, outcome: str | None, reason: str
) -> None:
    """Set, change or clear (`None`) the outcome, always with a reason (spec 002 §3 p.3)."""
    if outcome is not None and outcome not in OUTCOMES:
        raise ApplicationError(422, f"неизвестный итог {outcome!r}")
    application = await _existing(session, vacancy_id)
    reason = _required(reason, "причина")
    if outcome == application.outcome:
        raise ApplicationError(422, "итог не изменился")
    session.add(
        ApplicationEvent(
            application_id=application.id,
            kind="outcome",
            from_value=application.outcome,
            to_value=outcome,
            comment=reason,
        )
    )
    application.outcome = outcome
    await session.flush()


async def cancel(session: AsyncSession, vacancy_id: int) -> Released:
    """Undo a mistaken application while nothing happened after it; returns what it held."""
    application = await _existing(session, vacancy_id)
    count = await session.scalar(
        select(func.count()).where(ApplicationEvent.application_id == application.id)
    )
    if (count or 0) > 1:
        raise ApplicationError(409, "отклик нельзя отменить: после него уже были изменения")
    released = Released()
    released.add(application)
    await session.delete(application)
    await session.flush()
    return released


@dataclass
class ResumeRefs:
    """Where the application's resume came from (spec 016 §3.2, 020 §6)."""

    variant: CvVariant | None
    snapshot: CvSnapshot | None
    file: CvFile | None
    document: CvDocument | None


async def resume_refs(session: AsyncSession, application: Application) -> ResumeRefs:
    variant = (
        await session.get(CvVariant, application.cv_variant_id)
        if application.cv_variant_id
        else None
    )
    snapshot = (
        await session.get(CvSnapshot, application.cv_snapshot_id)
        if application.cv_snapshot_id
        else None
    )
    item = await session.get(CvFile, application.cv_file_id) if application.cv_file_id else None
    document = (
        await session.get(CvDocument, snapshot.document_id)
        if snapshot is not None and snapshot.document_id
        else None
    )
    return ResumeRefs(variant, snapshot, item, document)
