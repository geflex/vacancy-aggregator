"""The company registry in the database (spec 021 §3)."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.companies import registry
from vacancy_aggregator.db.models import Company, CompanyName, Source, Vacancy
from vacancy_aggregator.domain import position_sync

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
async def _empty(session: AsyncSession) -> None:
    """Tests that commit (the API ones) leave data behind; this test's transaction is rolled
    back, so it starts empty without touching them."""
    from sqlalchemy import text

    for table in ("vacancies", "vacancy_groups", "companies"):
        await session.execute(text(f"DELETE FROM {table}"))


async def _source(s: AsyncSession) -> None:
    if await s.get(Source, "src") is None:
        s.add(Source(id="src", platform="telegram", name="src"))
        await s.flush()


async def add(s: AsyncSession, company: str | None, manual: str | None = None) -> Vacancy:
    await _source(s)
    n = await s.scalar(select(func.count()).select_from(Vacancy))
    v = Vacancy(
        source_id="src",
        external_id=f"e{n}",
        title="Python developer",
        source_metadata={"company": company} if company else {},
        manual_metadata={"company": manual} if manual else {},
    )
    position_sync.new_vacancy(s, v)
    await position_sync.apply(s)
    return v


async def company_of(s: AsyncSession, raw: str) -> Company | None:
    refs = await registry.refs_of(s, [raw])
    return await s.get(Company, refs[raw].id) if raw in refs else None


async def names_of(s: AsyncSession, company_id: int) -> set[str]:
    return set(
        await s.scalars(select(CompanyName.name).where(CompanyName.company_id == company_id))
    )


async def test_flush_attaches_by_norm_and_key(session: AsyncSession) -> None:
    await add(session, "Водород")
    await add(session, "  водород ")  # same norm: no new name
    await add(session, "ЗАО «Водород»")  # same key: attached automatically
    await add(session, "VADAROD")  # a transliteration: a company of its own
    water = await company_of(session, "Водород")
    assert water is not None and water.name == "Водород"
    assert await names_of(session, water.id) == {"Водород", "ЗАО «Водород»"}
    assert (await company_of(session, "ЗАО «Водород»")).id == water.id
    assert (await company_of(session, "VADAROD")).id != water.id
    origin = await session.scalar(
        select(CompanyName.origin).where(CompanyName.name == "ЗАО «Водород»")
    )
    assert origin == "auto"


async def test_manual_value_is_attached(session: AsyncSession) -> None:
    v = await add(session, "Acme")
    v.manual_metadata = {"company": "Acme Corp"}
    position_sync.touch(session, v)
    await position_sync.apply(session)
    assert (await company_of(session, "Acme Corp")).id == (await company_of(session, "Acme")).id


async def test_sync_all_prefers_frequent_spelling_and_drops_garbage(session: AsyncSession) -> None:
    from sqlalchemy import text

    # Vacancies written around the registry (as before the migration): nothing attached yet.
    await _source(session)
    for i, company in enumerate(["ЗАО Ядро", "Ядро", "Ядро", "Ромашка"]):
        await session.execute(text("INSERT INTO vacancy_groups DEFAULT VALUES RETURNING id"))
        await session.execute(
            text(
                "INSERT INTO vacancies (source_id, external_id, title, source_metadata, group_id)"
                " VALUES ('src', :e, 't', jsonb_build_object('company', CAST(:c AS text)),"
                " currval('vacancy_groups_id_seq'))"
            ),
            {"e": f"raw{i}", "c": company},
        )
    await session.execute(text("DELETE FROM companies"))
    added, _ = await registry.sync_all(session)
    assert added == 3
    core = await company_of(session, "ЗАО Ядро")
    assert core.name == "Ядро"  # the most frequent spelling

    # Romashka's vacancy goes: its company is garbage; one with notes stays.
    await session.execute(text("DELETE FROM vacancies WHERE external_id = 'raw3'"))
    await registry.set_notes(session, core.id, "долгий найм")
    await session.execute(text("DELETE FROM vacancies WHERE source_metadata->>'company' <> ''"))
    _, dropped = await registry.sync_all(session)
    assert dropped == 1
    assert await session.get(Company, core.id) is not None


async def test_merge_split_rename(session: AsyncSession) -> None:
    v = await add(session, "Водород", manual="ЗАО Водород")
    await add(session, "VADAROD")
    water = await company_of(session, "ЗАО Водород")  # the effective value is attached
    vadarod = await company_of(session, "VADAROD")
    await registry.set_notes(session, water.id, "A")
    await registry.set_notes(session, vadarod.id, "B")

    pairs = await registry.duplicates(session)
    assert (min(water.id, vadarod.id), max(water.id, vadarod.id), "translit") in pairs

    merged = await registry.merge(session, water.id, vadarod.id)
    assert merged.notes == "A\n\nB"
    assert (await company_of(session, "VADAROD")).id == water.id
    assert await session.get(Company, vadarod.id) is None
    await session.refresh(v)
    assert v.manual_metadata == {"company": "ЗАО Водород"}  # spec §9 p.4

    await registry.rename(session, water.id, "Vadarod Group")
    assert "Vadarod Group" in await names_of(session, water.id)
    with pytest.raises(registry.CompanyError):
        await registry.rename(session, water.id, "  ")

    name_id = await session.scalar(select(CompanyName.id).where(CompanyName.name == "VADAROD"))
    alone = await registry.split(session, name_id)
    assert alone.name == "VADAROD" and alone.notes == ""
    assert (await company_of(session, "VADAROD")).id == alone.id
    pairs = await registry.duplicates(session)
    assert not [p for p in pairs if {p[0], p[1]} == {alone.id, water.id}]

    # A new spelling with the key of the split name goes where most such names are.
    await add(session, "ООО VADAROD")
    assert (await company_of(session, "ООО VADAROD")).id == alone.id


async def test_rename_conflicts(session: AsyncSession) -> None:
    await add(session, "Acme")
    await add(session, "Globex")
    acme = await company_of(session, "Acme")
    with pytest.raises(registry.CompanyError) as exc:
        await registry.rename(session, acme.id, "globex")
    assert exc.value.status == 409
    name_id = await session.scalar(select(CompanyName.id).where(CompanyName.name == "Acme"))
    with pytest.raises(registry.CompanyError):
        await registry.split(session, name_id)  # the only name


async def test_ids_matching_and_by_key(session: AsyncSession) -> None:
    await add(session, "Водород")
    await add(session, "ЗАО Водород")
    water = await company_of(session, "Водород")
    assert await registry.ids_matching(session, ["зао водород"]) == [water.id]
    assert await registry.ids_by_key(session, "ООО «Водород»") == [water.id]
    assert await registry.ids_matching(session, ["нет такой"]) == []
