"""Resumes: profile, variants, library, TeX documents, templates (specs 009–020)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from vacancy_aggregator.cv.match import Match


class CvVariantRef(BaseModel):
    id: int
    name: str


class CvProfileOut(BaseModel):
    document: dict[str, Any]
    version: int
    updated_at: datetime


class CvProfileIn(BaseModel):
    document: dict[str, Any]
    version: int | None = None


class CvDirectionChange(BaseModel):
    """«Сделать основным» / deleting a direction (spec 031 §3.4, §3.6): the variants it rewrites,
    those whose resume still changes, and the saved profile (none on a dry run)."""

    rewritten: list[str]
    changed: list[str]
    profile: CvProfileOut | None = None


class CvProfileVersionRestore(BaseModel):
    version: int | None = None


class CvVacancyRef(BaseModel):
    id: int
    title: str
    company: str | None


class CvVariantOut(BaseModel):
    id: int
    name: str
    parent_id: int | None
    vacancy: CvVacancyRef | None
    lang: str
    level: str
    direction: str | None = None  # the direction's specialization (spec 031)
    updated_at: datetime
    errors: int
    warnings: int


class CvVariantMatch(BaseModel):
    variant_id: int
    match: Match | None


class CvSnapshotMatch(BaseModel):
    snapshot_id: int
    match: Match | None


class CvDocumentMatch(BaseModel):
    document_id: int
    match: Match | None


class CvMatchesOut(BaseModel):
    """The profile, every variant and snapshot against one vacancy (spec 011 §6.6, 016 §8)."""

    profile: Match | None
    variants: list[CvVariantMatch]
    snapshots: list[CvSnapshotMatch] = []
    documents: list["CvDocumentMatch"] = []  # spec 020 §5.1


class CvCopyIn(BaseModel):
    """Spec 016 §7; `parent_id` left out — the same parent as the copied variant."""

    name: str | None = None
    parent_id: int | None = None
    vacancy_id: int | None = None


class CvLibraryApplication(BaseModel):
    vacancy_id: int
    title: str
    company: str | None
    stage: str
    outcome: str | None
    applied_at: datetime


class CvVersionRef(BaseModel):
    id: int
    number: int
    created_at: datetime


class CvSnapshotOut(BaseModel):
    """Spec 016 §3."""

    id: int
    name: str
    variant: CvVariantRef | None
    lang: str | None
    level: str | None
    direction: str | None = None  # a specialization (spec 031 §6.3)
    pdf_name: str
    pdf_size: int
    source_name: str | None
    has_markdown: bool
    has_text: bool
    errors: int
    warnings: int
    created_at: datetime
    updated_at: datetime
    applications: list[CvLibraryApplication]
    document: CvVariantRef | None = None  # a TeX document's snapshot (spec 020 §6)
    has_base: bool = False  # spec 017 §4: can be copied / inherited from
    profile_version: CvVersionRef | None = None
    children: list[CvVariantRef] = []
    manual: bool = False  # taken by hand, never removed automatically (spec 016 §3.2)


class CvSnapshotTake(BaseModel):
    """«Сделать снимок» (spec 016 §3.2); an empty name — the variant's or document's."""

    name: str = ""


class CvSnapshotTaken(BaseModel):
    snapshot: CvSnapshotOut
    existing: bool  # one with the same content was already there


class CvSnapshotCopy(BaseModel):
    """Spec 017 §5.2: `base` — «как в снимке» (`snapshot`) or the current profile."""

    name: str | None = None
    vacancy_id: int | None = None
    base: Literal["snapshot", "current"] = "snapshot"


class CvFileOut(BaseModel):
    """Spec 016 §4."""

    id: int
    name: str
    filename: str
    content_type: str
    size: int
    lang: str | None
    level: str | None
    direction: str | None = None  # a specialization (spec 031 §6.3)
    note: str
    origin: str
    created_at: datetime
    updated_at: datetime
    applications: list[CvLibraryApplication]


class CvDocumentOut(BaseModel):
    """A TeX document (spec 020 §4); `body` — only for one document, not in lists."""

    id: int
    name: str
    lang: str | None
    level: str | None
    note: str | None
    vacancy: "CvVacancyRef | None"
    source_variant: CvVariantRef | None
    source_snapshot: CvVariantRef | None
    skills: dict[str, float | None]  # skill → years; None — without years (§5.1, 018 §3.6)
    build_ok: bool | None
    build_pages: int | None
    build_error: str | None
    version: int
    created_at: datetime
    updated_at: datetime
    applications: list[CvLibraryApplication] = []
    snapshots: list[CvVariantRef] = []
    body: str | None = None


class CvDocumentCreate(BaseModel):
    origin: Literal["empty", "variant", "snapshot", "document"]
    source_id: int | None = None
    name: str | None = None
    vacancy_id: int | None = None


class CvDocumentSave(BaseModel):
    body: str
    version: int


class CvDocumentPatch(BaseModel):
    name: str | None = None
    lang: str | None = None
    level: str | None = None
    note: str | None = None
    vacancy_id: int | None = None
    skills: dict[str, float | None] | None = None


class CvDocumentPreview(BaseModel):
    body: str


class CvRename(BaseModel):
    name: str


class CvFilePatch(BaseModel):
    name: str | None = None
    lang: str | None = None
    level: str | None = None
    direction: str | None = None
    note: str | None = None


class CvVariantDetail(CvVariantOut):
    own: dict[str, Any]  # the variant's overrides
    inherited: dict[str, Any]  # the merged overrides of its ancestors (and a snapshot's base)
    resolution: dict[str, Any]  # cv, issues, elements (`cv.resolve.Resolution`)
    parent_snapshot: "CvVariantRef | None" = None  # spec 017 §5.4 (at the chain's root)
    root_id: int = 0  # the chain's root: pinning and «Перенести» are its (spec 017 §5.3)
    profile_version: CvVersionRef | None = None  # pinned
    profile: dict[str, Any] | None = None  # the pinned version's document, for the editor
    edits: int = 0  # own edits and their summary (spec 009 §4.5)
    edits_summary: list[str] = []


class CvVariantCreate(BaseModel):
    name: str
    parent_id: int | None = None
    vacancy_id: int | None = None
    overrides: dict[str, Any] = {}


class CvVariantPatch(BaseModel):
    """Only the fields present are changed; `overrides` is the variant's own, as a whole."""

    name: str | None = None
    parent_id: int | None = None
    vacancy_id: int | None = None
    overrides: dict[str, Any] | None = None
    detach: bool = False


class CvTemplateCreate(BaseModel):
    name: str
    copy_from: str  # a template id: built-in or own (spec 010 §3.1)


class CvTemplatePatch(BaseModel):
    name: str | None = None
    body: str | None = None


class CvTemplateCheck(BaseModel):
    body: str  # unsaved text of the template
    variant_id: int  # the variant to build with it
