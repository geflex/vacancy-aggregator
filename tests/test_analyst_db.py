"""Spec 025 §3, §5: the analyst's views, sandbox and match views on a real Postgres.

The role is checked with `SET ROLE va_analyst` on the admin connection: its password is never set
here, since the role is shared by every database of the server (the dev server included).
"""

from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.analyst.lookup import Registries, lookup
from vacancy_aggregator.analyst.match import match_settings
from vacancy_aggregator.analyst.places import places_settings
from vacancy_aggregator.analyst.sandbox import ExecutionError, Sandbox
from vacancy_aggregator.analyst.schema import describe
from vacancy_aggregator.db.models import Source, Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.domain.skill_match import page_matches
from vacancy_aggregator.places.registry import City, Country, PlaceRegistry
from vacancy_aggregator.skills.registry import Registry, SkillEntry
from vacancy_aggregator.specializations.registry import SpecializationRegistry

pytestmark = pytest.mark.db

MINE = {"python": 6.0, "django": None}


@pytest.fixture
def sandbox(database_url: str):
    admin = (
        make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    )

    def make(timeout: timedelta = timedelta(seconds=5), row_limit: int = 100) -> Sandbox:
        async def connect() -> asyncpg.Connection:
            conn = await asyncpg.connect(admin)
            await conn.execute("SET ROLE va_analyst")
            return conn

        return Sandbox(connect, timeout=timeout, row_limit=row_limit)

    return make


@pytest.fixture
async def data(db: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    async with db.begin() as s:
        s.add_all(
            [
                Source(id="hh", platform="hh", name="hh.ru"),
                Source(id="tg-jobs", platform="tg", name="jobs"),
            ]
        )
        await s.flush()
        made = {
            "py": Vacancy(
                source_id="hh",
                external_id="1",
                title="Python Developer",
                description_text="Django",
                source_metadata={
                    "company": "Acme",
                    "seniority": "senior",
                    "salary_from": 300000,
                    "salary_currency": "RUB",
                    "salary_period": "month",
                    "salary_gross": False,
                    "work_format": ["remote", "hybrid"],
                    "specialization": ["Backend"],
                    "skills": [
                        {"name": "Python", "min_years": 3},
                        {"name": "Django", "optional": True},
                        {"name": "Kafka", "extracted": True},
                    ],
                    "hh.experience": "3–6 лет",
                    "hh.it_accredited": True,
                },
            ),
            "tg": Vacancy(
                source_id="tg-jobs",
                external_id="2",
                title="Go dev",
                source_metadata={
                    "contacts": ["@hr"],
                    "place": "Москва",  # a single string counts as a list of one
                    "tg.channel": "@jobs",
                    "salary_from": "много",  # odd value: NULL, not an error
                    "skills": [{"name": "Go", "min_years": 10}, {"name": "Python"}],
                },
            ),
            "bare": Vacancy(source_id="hh", external_id="3", title="Без навыков"),
        }
        for v in made.values():
            position_sync.new_vacancy(s, v)
        await position_sync.apply(s)
        made["py"].group.notes = "звонили"
        made["tg"].group.priority = 4
        made["tg"].group.hidden = True
        made["tg"].group.hide_reasons = ["location", "stack"]
        made["bare"].group.hide_reasons = ["salary"]  # shown again: the reason stays (029 §3.3)
        made["bare"].group.returned_at = datetime(2026, 11, 14, tzinfo=UTC)
        return {k: v.id for k, v in made.items()}


async def test_views(data: dict[str, int], sandbox) -> None:
    box = sandbox()
    r = await box.run(
        "SELECT id, platform, company, seniority, salary_from, salary_gross, has_notes, hidden"
        " FROM vacancies ORDER BY id"
    )
    assert r.columns[:3] == ["id", "platform", "company"]
    assert r.rows == [
        [data["py"], "hh", "Acme", "senior", 300000, False, True, False],
        [data["tg"], "tg", None, None, None, None, False, True],
        [data["bare"], "hh", None, None, None, None, False, False],
    ]
    skills = await box.run(
        "SELECT vacancy_id, skill, extracted, optional, min_years FROM vacancy_skills"
        " ORDER BY vacancy_id, skill"
    )
    assert skills.rows == [
        [data["py"], "Django", False, True, None],
        [data["py"], "Kafka", True, False, None],
        [data["py"], "Python", False, False, 3],
        [data["tg"], "Go", False, False, 10],
        [data["tg"], "Python", False, False, None],
    ]
    lists = await box.run_many(
        [
            "SELECT work_format FROM vacancy_work_formats ORDER BY 1",
            "SELECT place FROM vacancy_places",
            "SELECT contact FROM vacancy_contacts",
            "SELECT platform, field, value, value_text FROM vacancy_platform_fields ORDER BY 2",
        ]
    )
    assert [r.rows for r in lists[:3]] == [[["hybrid"], ["remote"]], [["Москва"]], [["@hr"]]]
    assert lists[3].rows == [
        ["hh", "hh.experience", "3–6 лет", "3–6 лет"],
        ["hh", "hh.it_accredited", True, "true"],
        ["tg", "tg.channel", "@jobs", "@jobs"],
    ]


async def test_role_reads_only_the_analyst_views(data: dict[str, int], sandbox) -> None:
    box = sandbox()
    for table in ("public.cv_profile", "public.applications", "public.llm_generations"):
        with pytest.raises(ExecutionError, match="permission denied"):
            await box.run(f"SELECT * FROM {table}")
    with pytest.raises(ExecutionError, match="permission denied"):
        await box.run("SELECT * FROM public.vacancies")  # the views only, not the tables
    with pytest.raises(ExecutionError, match="read-only"):
        await box.run("CREATE TEMP TABLE t (x int)")


async def test_timeout_and_row_limit(data: dict[str, int], sandbox) -> None:
    with pytest.raises(ExecutionError, match="statement timeout"):
        await sandbox(timeout=timedelta(milliseconds=200)).run("SELECT pg_sleep(2)")
    r = await sandbox(row_limit=2).run("SELECT id FROM vacancies ORDER BY id")
    assert len(r.rows) == 2 and r.truncated
    r = await sandbox(row_limit=3).run("SELECT id FROM vacancies ORDER BY id")
    assert len(r.rows) == 3 and not r.truncated
    empty = await sandbox().run("SELECT id FROM vacancies WHERE false")
    assert empty.columns == ["id"] and empty.rows == []


async def test_match_views_equal_the_feed_badge(
    data: dict[str, int], sandbox, db: async_sessionmaker[AsyncSession]
) -> None:
    registry = Registry.empty()
    views = frozenset({"vacancy_match", "vacancy_missing_skills", "vacancy_short_skills"})
    async with db() as s:
        settings = await match_settings(s, registry, views, mine=MINE)
        vacancies = list(await s.scalars(select(Vacancy)))
        feed = await page_matches(s, [v.id for v in vacancies], MINE, 0)
        assert await match_settings(s, registry, frozenset({"vacancies"})) == {}
    box = sandbox()
    scores = await box.run("SELECT vacancy_id, score FROM vacancy_match ORDER BY 1", settings)
    expected = sorted([vid, m.score] for vid, m in feed.items() if m is not None)
    assert scores.rows == expected
    assert data["bare"] not in [vid for vid, _ in scores.rows]  # no skills, no score
    missing = await box.run(
        "SELECT vacancy_id, skill FROM vacancy_missing_skills ORDER BY 2", settings
    )
    assert missing.rows == [[data["tg"], "Go"], [data["py"], "Kafka"]]
    short = await box.run("SELECT skill, years, min_years FROM vacancy_short_skills", settings)
    assert short.rows == []  # Python: 6 years against 3; Go is missing, not short
    # without the settings the views are empty, not an error
    assert (await box.run("SELECT * FROM vacancy_match")).rows == []
    # «few skills» (spec 011 §6.2): the views score as the feed with the same floor
    async with db() as s:
        soft = await match_settings(s, registry, views, mine=MINE, floor=4)
        feed = await page_matches(s, [v.id for v in vacancies], MINE, 4)
    scores = await box.run("SELECT vacancy_id, score FROM vacancy_match ORDER BY 1", soft)
    assert scores.rows == sorted([vid, m.score] for vid, m in feed.items() if m is not None)
    assert scores.rows != expected


async def test_describe(data: dict[str, int], sandbox) -> None:
    text = await describe(sandbox(), profile_filled=False)
    assert "Вакансий: 3, позиций: 3." in text
    assert "`seniority`: NULL (2), senior (1)" in text
    assert "  - hh: hh.experience, hh.it_accredited" in text  # names, no values
    assert "«hh.ru»" not in text  # sources are looked up
    assert "«3–6 лет»" not in text and "## Справочники" in text
    assert "Профиль резюме пользователя пуст" in text
    assert "## Подводные камни" in text


async def test_set_password_lets_the_role_log_in(database_url: str) -> None:
    """On a role of the test's own: the shared `va_analyst` keeps its password."""
    import uuid

    from vacancy_aggregator.analyst.role import analyst_dsn, set_password

    admin = (
        make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    )
    role = f"va_test_{uuid.uuid4().hex[:8]}"
    conn = await asyncpg.connect(admin)
    try:
        assert not await set_password(database_url, "x", role)  # no role yet
        await conn.execute(f"CREATE ROLE {role} NOLOGIN")
        password = "pa'ss word"  # quoting
        assert await set_password(database_url, password, role)
        dsn = analyst_dsn(database_url, password).replace("va_analyst", role, 1)
        other = await asyncpg.connect(dsn)
        assert await other.fetchval("SELECT current_user") == role
        await other.close()
    finally:
        await conn.execute(f"DROP ROLE IF EXISTS {role}")
        await conn.close()


PLACES = PlaceRegistry(
    [
        Country("Россия", "RU", ("Russia",), (City("Москва", ("Moscow",)),)),
        Country("Польша", "PL"),
    ]
)


async def test_new_columns_and_places(data: dict[str, int], sandbox) -> None:
    box = sandbox()
    r = await box.run(
        "SELECT id, priority, hidden, hidden_at IS NOT NULL, link_pending, link_score,"
        " updated_at IS NOT NULL FROM vacancies ORDER BY id"
    )
    assert r.rows == [
        [data["py"], None, False, False, False, None, True],
        [data["tg"], 4, True, False, False, None, True],  # hidden by hand here, no hidden_at
        [data["bare"], None, False, False, False, None, True],
    ]
    sql = (
        "SELECT p.country, count(*) FROM vacancy_places vp JOIN places p ON p.place = vp.place"
        " GROUP BY 1"
    )
    settings = places_settings(PLACES, frozenset({"places"}))
    assert (await box.run(sql, settings)).rows == [["Россия", 1]]  # Москва is in Россия
    nodes = await box.run("SELECT place, kind, country FROM places ORDER BY 1", settings)
    assert nodes.rows == [
        ["Москва", "city", "Россия"],
        ["Польша", "country", "Польша"],
        ["Россия", "country", "Россия"],
    ]
    assert (await box.run("SELECT * FROM places")).rows == []  # no setting: empty


async def test_lookup(data: dict[str, int], sandbox) -> None:
    box = sandbox(row_limit=1)  # dictionaries are not cut by the sandbox's row limit
    reg = Registries(
        skills=Registry([SkillEntry("PostgreSQL", ("Postgres",)), SkillEntry("Python", ("py",))]),
        places=PLACES,
        specializations=SpecializationRegistry([]),
    )
    found = await lookup(box, reg, "places", "moscow", 10)
    assert found.rows == [["Москва", "city", "Россия", 1, None]]
    russia = await lookup(box, reg, "places", "russia", 10)
    assert russia.rows == [["Россия", "country", "Россия", 0, 1]]  # its city's vacancy
    skills = await lookup(box, reg, "skills", "", 10)
    assert skills.total == 4 and skills.rows[0] == ["Python", 2]
    assert (await lookup(box, reg, "skills", "py", 10)).rows == [["Python", 2]]
    companies = await lookup(box, reg, "companies", "acme", 10)
    assert companies.total == 1 and companies.rows[0][1:] == ["Acme", "", 1]
    fields = await lookup(box, reg, "platform_fields", "hh.exp", 10)
    assert fields.rows == [["hh.experience", 1, 1, "3–6 лет (1)"]]
    assert (await lookup(box, reg, "tags", "x", 10)).total == 0
    sources = await lookup(box, reg, "sources", "job", 10)
    assert sources.rows == [["tg-jobs", "tg", "jobs", True, 1]]
    assert (await lookup(box, reg, "sources", "", 10)).rows[0] == ["hh", "hh", "hh.ru", True, 2]


async def test_hide_reasons(data: dict[str, int], sandbox) -> None:
    """Hiding reasons and returns of the position (spec 025 §3, spec 029)."""
    box = sandbox()
    r = await box.run("SELECT id, hide_reasons, returned_at IS NOT NULL FROM vacancies ORDER BY id")
    assert r.rows == [
        [data["py"], [], False],
        [data["tg"], ["location", "stack"], False],
        [data["bare"], ["salary"], True],
    ]
    hidden = await box.run(
        "SELECT id FROM vacancies WHERE hidden AND 'location' = ANY(hide_reasons)"
    )
    assert hidden.rows == [[data["tg"]]]
    by_reason = await box.run(
        "SELECT reason, count(DISTINCT position_id) FROM vacancies, unnest(hide_reasons) reason"
        " GROUP BY 1 ORDER BY 1"
    )
    assert by_reason.rows == [["location", 1], ["salary", 1], ["stack", 1]]
