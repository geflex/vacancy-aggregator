"""Skill renames, legacy upgrades, export and import of resumes (spec 009 §9; 018 §4.1)."""

import contextlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.cv.legacy import (
    overrides_are_legacy,
    profile_is_legacy,
    registry_categories,
    upgrade_profile,
)
from vacancy_aggregator.cv.model import Profile, clean, merge
from vacancy_aggregator.cv.projects import expand_show_projects
from vacancy_aggregator.cv.refs import rename_in_overrides, rename_in_profile
from vacancy_aggregator.cv.render import (
    ENGINES,
    LAYOUT_FIELDS,
)
from vacancy_aggregator.db.models import (
    CvDocument,
    CvProfileVersion,
    CvSnapshot,
    CvTemplate,
    CvVariant,
    Vacancy,
)
from vacancy_aggregator.domain.cv.purpose import archived_specializations

from .errors import CvError, clean_overrides, parse_profile
from .profile import document_hash, get_profile, new_version
from .templates import _check_body, list_templates
from .variants import all_variants

# --- skills, export -----------------------------------------------------------------------------


async def rename_skill(session: AsyncSession, old: str, new: str) -> None:
    """A registry skill was renamed: its references in the profile, its versions, variants and
    snapshot bases and TeX documents' skills follow (spec 017 §3, 020 §5.1); snapshot outputs
    never change."""
    for version in await session.scalars(select(CvProfileVersion)):
        renamed = rename_in_profile(version.document, old, new)
        if renamed != version.document:
            version.document = renamed
            version.document_hash = document_hash(renamed)
    for snapshot in await session.scalars(
        select(CvSnapshot).where(CvSnapshot.overrides.is_not(None))
    ):
        assert snapshot.overrides is not None
        overrides = rename_in_overrides(snapshot.overrides, old, new)
        if overrides != snapshot.overrides:
            snapshot.overrides = overrides
    for variant in await all_variants(session):
        overrides = rename_in_overrides(variant.overrides, old, new)
        if overrides != variant.overrides:
            variant.overrides = overrides
    from vacancy_aggregator.domain import cv_documents  # it builds on this module

    for document in await cv_documents.all_documents(session):  # spec 020 §5.1
        cv_documents.rename_skill(document, old, new)
    row = await get_profile(session)
    renamed_profile = rename_in_profile(row.document, old, new)
    if renamed_profile != row.document:
        row.document = renamed_profile
        row.version += 1
        await session.flush()
        await new_version(session, row)
    await session.flush()


def legacy_categories(path: Path) -> list[dict[str, Any]]:
    """The categories `skills.yaml` held before spec 018; [] if none or unreadable."""
    try:
        data = YAML(typ="safe").load(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, YAMLError):
        return []
    return registry_categories(data)


async def upgrade_documents(session: AsyncSession, categories: list[dict[str, Any]]) -> int:
    """Documents written before spec 018 are rewritten in its format (§4.1): the profile and its
    versions (the profile's number does not change), variants and snapshot bases. Idempotent;
    returns how many were rewritten."""
    done = 0

    def profile_doc(document: dict[str, Any]) -> dict[str, Any]:
        return Profile.model_validate(upgrade_profile(document, categories)).model_dump(mode="json")

    row = await get_profile(session)
    if profile_is_legacy(row.document):
        row.document = profile_doc(row.document)
        done += 1
    for version in await session.scalars(select(CvProfileVersion)):
        if profile_is_legacy(version.document):
            version.document = profile_doc(version.document)
            version.document_hash = document_hash(version.document)
            done += 1
    for variant in await all_variants(session):
        if overrides_are_legacy(variant.overrides):
            variant.overrides = clean(variant.overrides)
            done += 1
    for snapshot in await session.scalars(
        select(CvSnapshot).where(CvSnapshot.overrides.is_not(None))
    ):
        assert snapshot.overrides is not None
        if overrides_are_legacy(snapshot.overrides):
            snapshot.overrides = clean(snapshot.overrides)
            done += 1
    await session.flush()
    return done


def version_out(version: CvProfileVersion) -> dict[str, Any]:
    return {
        "id": version.id,
        "number": version.number,
        "document": version.document,
        "created_at": version.created_at.isoformat(),
    }


async def export_all(session: AsyncSession) -> dict[str, Any]:
    """Pinned variants carry their versions; a snapshot's child — the snapshot's base, so a JSON
    import without snapshots can flatten it (spec 017 §8)."""
    variants = await all_variants(session)
    version_ids = {v.profile_version_id for v in variants if v.profile_version_id}
    snapshot_ids = {v.parent_snapshot_id for v in variants if v.parent_snapshot_id}
    snapshots = (
        {
            s.id: s
            for s in await session.scalars(
                select(CvSnapshot).where(CvSnapshot.id.in_(snapshot_ids))
            )
        }
        if snapshot_ids
        else {}
    )
    versions = (
        list(
            await session.scalars(
                select(CvProfileVersion).where(CvProfileVersion.id.in_(version_ids))
            )
        )
        if version_ids
        else []
    )

    def variant_out(v: CvVariant) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": v.id,
            "name": v.name,
            "specializations": v.specializations,
            "note": v.note,
            "parent_id": v.parent_id,
            "vacancy_id": v.vacancy_id,
            "overrides": v.overrides,
        }
        if v.profile_version_id:
            out["profile_version_id"] = v.profile_version_id
        snapshot = snapshots.get(v.parent_snapshot_id) if v.parent_snapshot_id else None
        if snapshot is not None:
            out["parent_snapshot_id"] = snapshot.id
            out["snapshot_base"] = snapshot.overrides or {}
        return out

    documents = await session.scalars(select(CvDocument).order_by(CvDocument.id))
    return {
        "profile": (await get_profile(session)).document,
        "profile_versions": [version_out(x) for x in versions],
        "variants": [variant_out(v) for v in variants],
        "documents": [  # spec 020 §8
            {
                "id": d.id,
                "name": d.name,
                "specializations": d.specializations,
                "body": d.body,
                "initial_body": d.initial_body,
                "lang": d.lang,
                "note": d.note,
                "vacancy_id": d.vacancy_id,
                "source_variant_id": d.source_variant_id,
                "source_snapshot_id": d.source_snapshot_id,
                "experience": d.experience,
                "created_at": d.created_at.isoformat(),
            }
            for d in documents
        ],
        "templates": [
            t.model_dump(exclude={"builtin"})
            for t in await list_templates(session)
            if not t.builtin
        ],
    }


@dataclass
class Imported:
    """Exported ids → new ones; snapshot children were flattened: new variant id → (exported
    snapshot id, the variant's own overrides) to link them back when snapshots come too."""

    variants: dict[Any, int] = field(default_factory=dict)
    versions: dict[Any, int] = field(default_factory=dict)
    templates: dict[str, str] = field(default_factory=dict)
    flattened: dict[int, tuple[Any, dict[str, Any]]] = field(default_factory=dict)
    documents: dict[Any, int] = field(default_factory=dict)
    # New document id → the exported snapshot it was made from, to link when snapshots come too.
    document_snapshots: dict[int, Any] = field(default_factory=dict)


async def import_versions(
    session: AsyncSession,
    versions: list[Any],
    into: dict[Any, int],
    categories: list[dict[str, Any]] | None = None,
) -> None:
    """Profile versions of an export; one with the same document here is reused. `categories` —
    for documents written before spec 018 (`legacy.registry_categories`)."""
    for item in versions:
        if not isinstance(item, dict) or not isinstance(item.get("document"), dict):
            continue
        if item.get("id") in into:
            continue
        document = parse_profile(upgrade_profile(item["document"], categories)).model_dump(
            mode="json"
        )
        digest = document_hash(document)
        existing = await session.scalar(
            select(CvProfileVersion.id).where(CvProfileVersion.document_hash == digest).limit(1)
        )
        if existing is None:
            created = CvProfileVersion(
                number=int(item.get("number") or 0), document=document, document_hash=digest
            )
            session.add(created)
            await session.flush()
            existing = created.id
        into[item.get("id")] = existing


async def import_all(
    session: AsyncSession, data: dict[str, Any], categories: list[dict[str, Any]] | None = None
) -> Imported:
    """Replaces the profile, every variant and own template; ids are reassigned, parents and
    chosen templates follow; a vacancy that does not exist here is dropped. Snapshots in
    applications stay (their link is reset); a snapshot's child is flattened onto its base."""
    if (
        categories is None
    ):  # an export made before spec 018 still has its categories in the registry
        categories = legacy_categories(get_env().skills_path)
    profile = parse_profile(upgrade_profile(data.get("profile") or {}, categories))
    variants = data.get("variants") or []
    templates = data.get("templates") or []
    for t in templates:
        if not isinstance(t, dict) or not str(t.get("name") or "").strip():
            raise CvError(422, "импорт: у шаблона нет названия")
        if t.get("engine") not in ENGINES:
            raise CvError(422, f"импорт: неизвестный движок шаблона «{t['name']}»")
        _check_body(t["engine"], str(t.get("body") or ""))
    known = {v.get("id") for v in variants}
    for v in variants:
        if not isinstance(v, dict) or not str(v.get("name") or "").strip():
            raise CvError(422, "импорт: у варианта нет названия")
        if v.get("parent_id") is not None and v["parent_id"] not in known:
            raise CvError(
                422, f"импорт: родитель {v['parent_id']} варианта «{v['name']}» не найден"
            )
        clean_overrides(v.get("overrides") or {})
    documents = data.get("documents")  # absent in exports made before spec 020: keep ours
    for d in documents or []:
        if not isinstance(d, dict) or not str(d.get("name") or "").strip():
            raise CvError(422, "импорт: у TeX-документа нет названия")
        if not isinstance(d.get("body"), str):
            raise CvError(422, f"импорт: у TeX-документа «{d['name']}» нет текста")

    row = await get_profile(session)
    row.document = profile.model_dump(mode="json")
    row.version += 1
    await session.execute(update(CvVariant).values(parent_id=None))
    for old in await all_variants(session):
        await session.delete(old)
    await session.execute(delete(CvTemplate))
    await session.flush()

    result = Imported()
    await import_versions(session, data.get("profile_versions") or [], result.versions, categories)
    template_ids = result.templates
    for t in templates:
        created_template = CvTemplate(
            name=str(t["name"]).strip(), engine=t["engine"], body=t["body"]
        )
        session.add(created_template)
        await session.flush()
        template_ids[str(t.get("id"))] = str(created_template.id)

    def overrides_of(v: dict[str, Any], key: str = "overrides") -> dict[str, Any]:
        # A pre-2026-11-19 export: the variant's show_projects → the companies' (spec 010 §5).
        raw = expand_show_projects(v.get(key) or {}, [c.id for c in profile.companies])
        overrides = clean(raw)
        layout = overrides.get("layout") or {}
        moved = {
            f: template_ids[layout[f]]
            for f in LAYOUT_FIELDS.values()
            if layout.get(f) in template_ids
        }
        if moved:  # in one pass: a new id may equal another exported one
            overrides = clean({**overrides, "layout": {**layout, **moved}})
        return overrides

    vacancy_ids = {v["vacancy_id"] for v in variants if isinstance(v.get("vacancy_id"), int)}
    existing = (
        set(await session.scalars(select(Vacancy.id).where(Vacancy.id.in_(vacancy_ids))))
        if vacancy_ids
        else set()
    )
    new_ids: dict[Any, int] = {}
    pending = list(variants)
    while pending:  # parents first
        ready = [v for v in pending if v.get("parent_id") is None or v["parent_id"] in new_ids]
        if not ready:
            raise CvError(422, "импорт: цикл наследования вариантов")
        for v in ready:
            own = overrides_of(v)
            root = v.get("parent_id") is None
            overrides = own
            if root and v.get("parent_snapshot_id") is not None:
                overrides = clean(merge(overrides_of(v, "snapshot_base"), own))
            created = CvVariant(
                specializations=archived_specializations(v),
                note=str(v.get("note") or ""),
                name=str(v["name"]).strip(),
                parent_id=new_ids.get(v.get("parent_id")),
                vacancy_id=v.get("vacancy_id") if v.get("vacancy_id") in existing else None,
                overrides=overrides,
                profile_version_id=result.versions.get(v.get("profile_version_id"))
                if root
                else None,
            )
            session.add(created)
            await session.flush()
            new_ids[v.get("id")] = created.id
            if root and v.get("parent_snapshot_id") is not None:
                result.flattened[created.id] = (v["parent_snapshot_id"], own)
            pending.remove(v)
    result.variants = new_ids
    if documents is not None:
        await _import_documents(session, documents, result)
    await session.flush()
    await new_version(session, row)
    return result


async def _import_documents(
    session: AsyncSession, documents: list[dict[str, Any]], result: Imported
) -> None:
    """TeX documents are replaced like variants (spec 020 §8); their snapshots keep theirs."""
    await session.execute(delete(CvDocument))
    vacancy_ids = {d["vacancy_id"] for d in documents if isinstance(d.get("vacancy_id"), int)}
    existing = (
        set(await session.scalars(select(Vacancy.id).where(Vacancy.id.in_(vacancy_ids))))
        if vacancy_ids
        else set()
    )
    for d in documents:
        experience = d.get("experience")
        if not isinstance(experience, dict):
            experience = {}
        created = CvDocument(
            specializations=archived_specializations(d),
            name=str(d["name"]).strip(),
            body=d["body"],
            initial_body=d["initial_body"] if isinstance(d.get("initial_body"), str) else d["body"],
            lang=d.get("lang") if d.get("lang") in ("ru", "en") else None,
            note=d.get("note") if isinstance(d.get("note"), str) else None,
            vacancy_id=d.get("vacancy_id") if d.get("vacancy_id") in existing else None,
            source_variant_id=result.variants.get(d.get("source_variant_id")),
            experience={
                str(k): float(v)
                for k, v in experience.items()
                if isinstance(v, int | float) and not isinstance(v, bool) and v >= 0
            },
        )
        if isinstance(d.get("created_at"), str):
            with contextlib.suppress(ValueError):
                created.created_at = datetime.fromisoformat(d["created_at"])
        session.add(created)
        await session.flush()
        result.documents[d.get("id")] = created.id
        if d.get("source_snapshot_id") is not None and created.source_variant_id is None:
            result.document_snapshots[created.id] = d["source_snapshot_id"]
