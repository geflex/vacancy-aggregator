"""Resumes: profile, variants, library, TeX documents, templates (specs 009–020)."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints, field_validator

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


class CvProfileVersionRestore(BaseModel):
    version: int | None = None


class CvVacancyRef(BaseModel):
    id: int
    title: str
    company: str | None


class AttachedExternalCv(BaseModel):
    id: int
    platform: str
    name: str


class CvVariantOut(BaseModel):
    specializations: list[str]
    note: str
    id: int
    name: str
    parent_id: int | None
    vacancy: CvVacancyRef | None
    lang: str
    updated_at: datetime
    errors: int
    warnings: int
    external_cvs: list[AttachedExternalCv] = []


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


class CvVariantChild(BaseModel):
    """Spec 016 §7: a heir of a variant — its parent is the variant, it has no own overrides."""

    name: str | None = None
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


class CvSnapshotAlt(BaseModel):
    """The same snapshot in the other language (spec 033 §4, §6.2)."""

    lang: str
    pdf_name: str
    pdf_size: int
    source_name: str | None


class CvSnapshotOut(BaseModel):
    specializations: list[str]
    note: str
    """Spec 016 §3."""

    id: int
    name: str
    variant: CvVariantRef | None
    lang: str | None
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
    alternates: list[CvSnapshotAlt] = []  # the second language, if any (spec 033 §6.2)
    document: CvVariantRef | None = None  # a TeX document's snapshot (spec 020 §6)
    has_base: bool = False  # spec 017 §4: can be copied / inherited from
    profile_version: CvVersionRef | None = None
    children: list[CvVariantRef] = []
    manual: bool = False  # taken by hand, never removed automatically (spec 016 §3.2)
    # The snapshot keeps a resolved CV, so a cover letter can be generated from it (spec 034 §2).
    has_resolved: bool = False
    external_cvs: list[AttachedExternalCv] = []


class CvSnapshotTake(BaseModel):
    """«Сделать снимок» (spec 016 §3.2); an empty name — the variant's or document's.
    `allow_single_language` — the second language did not build, make it one-language (033 §6.3)."""

    name: str = ""
    allow_single_language: bool = False


class CvSnapshotTaken(BaseModel):
    snapshot: CvSnapshotOut
    existing: bool  # one with the same content was already there


class CvSnapshotCopy(BaseModel):
    """Spec 017 §5.2: `base` — «как в снимке» (`snapshot`) or the current profile."""

    name: str | None = None
    vacancy_id: int | None = None
    base: Literal["snapshot", "current"] = "snapshot"


class CvFileOut(BaseModel):
    specializations: list[str]
    """Spec 016 §4."""

    id: int
    name: str
    filename: str
    content_type: str
    size: int
    lang: str | None
    note: str
    origin: str
    created_at: datetime
    updated_at: datetime
    applications: list[CvLibraryApplication]


class CvDocumentOut(BaseModel):
    specializations: list[str]
    """A TeX document (spec 020 §4); `body` — only for one document, not in lists."""

    id: int
    name: str
    lang: str | None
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


class CvPurposePatch(BaseModel):
    specializations: list[str] = []
    note: str | None = None

    @field_validator("specializations")
    @classmethod
    def unique_names(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("Специализации не должны повторяться")
        return values

    @field_validator("note")
    @classmethod
    def clean_note(cls, value: str | None) -> str | None:
        return "" if value is not None and not value.strip() else value


class CvDocumentPatch(CvPurposePatch):
    name: str | None = None
    lang: str | None = None
    vacancy_id: int | None = None
    skills: dict[str, float | None] | None = None


class CvDocumentPreview(BaseModel):
    body: str


class CvRename(CvPurposePatch):
    name: str | None = None


class CvFilePatch(CvPurposePatch):
    name: str | None = None
    lang: str | None = None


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


class CvVariantPatch(CvPurposePatch):
    """Only the fields present are changed; `overrides` is the variant's own, as a whole."""

    name: str | None = None
    parent_id: int | None = None
    vacancy_id: int | None = None
    overrides: dict[str, Any] | None = None
    detach: bool = False


ExternalCvName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ExternalCvCreate(BaseModel):
    platform: str
    name: ExternalCvName
    link: str
    variant_id: int | None = None
    snapshot_id: int | None = None


class ExternalCvPatch(BaseModel):
    name: ExternalCvName | None = None
    link: str | None = None
    variant_id: int | None = None
    snapshot_id: int | None = None

    @field_validator("name", "link")
    @classmethod
    def required_text(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("поле не может быть null")
        return value


class ExternalCvOut(BaseModel):
    id: int
    platform: str
    name: str
    link: str
    variant_id: int | None = None
    snapshot_id: int | None = None
    created_at: datetime
    updated_at: datetime


class CvTemplateCreate(BaseModel):
    name: str
    copy_from: str  # a template id: built-in or own (spec 010 §3.1)


class CvTemplatePatch(BaseModel):
    name: str | None = None
    body: str | None = None


class CvTemplateCheck(BaseModel):
    body: str  # unsaved text of the template
    variant_id: int  # the variant to build with it


class CvSuggestionOut(BaseModel):
    """One suggestion as the page sees it (spec 037 §7): `value` stays inside the adaptation."""

    id: str
    kind: str
    section: str
    ref: str
    target: str
    reason: str
    note: str | None = None
    before: Any = None
    after: Any = None
    status: str


class CvAdaptationOut(BaseModel):
    id: int
    created_at: datetime
    variant_id: int
    vacancy_id: int | None
    lang: str
    command_id: str | None
    preset_id: str | None = None
    provider_id: str
    protocol: str
    model: str
    params: dict[str, Any]
    base_hash: str
    status: str
    error: str | None
    suggestions: list[CvSuggestionOut] = []
    input_tokens: int | None
    output_tokens: int | None
    duration_ms: int | None
    decided_at: datetime | None


class CvAdaptationDetail(CvAdaptationOut):
    system_prompt: str
    user_prompt: str
    warnings: list[dict[str, Any]] = []


class CvAdaptationGenerate(BaseModel):
    command_id: str | None = None


class CvAdaptationApplyIn(BaseModel):
    accepted: list[str] = []
    base_hash: str | None = None


class CvAdaptationApplied(BaseModel):
    variant: CvVariantDetail
    adaptation: CvAdaptationDetail
