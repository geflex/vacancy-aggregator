"""Spec 028 §3: revisions — what the platform changed — on a real Postgres.

Items are built from a saved hh page (edited where the platform «changes» the vacancy) through
the connector's own `from_inputs`, as a run builds them; an older parser is simulated by patching
`parse_detail` while the first version is collected.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.connectors import hh
from vacancy_aggregator.connectors.base import Connector, GoneError, NormalizedVacancy
from vacancy_aggregator.connectors.followed import Target, apply_followed, not_followed
from vacancy_aggregator.connectors.telegram import TgPost
from vacancy_aggregator.connectors.telegram import to_vacancy as post_vacancy
from vacancy_aggregator.connectors.web_inputs import slim_html, web_inputs
from vacancy_aggregator.db.models import Run, Vacancy, VacancyInput, VacancyRevision
from vacancy_aggregator.domain import revisions
from vacancy_aggregator.domain.deletion import delete_vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import reextract, upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.runs.refresh import enqueue_refresh, refresh_vacancy
from vacancy_aggregator.telegram_links import TelegramTarget

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    "keywords: [python]\nsources: [{id: hh, platform: hh, schedule: 2h},"
    " {id: tg, platform: telegram, url: '@belit_jobs', schedule: 2h}]",
    Path("s.yaml"),
).settings
VID = "138858145"
PAGE = (Path(__file__).parent / "fixtures" / "hh" / f"vacancy-{VID}.html").read_text()
CARD = hh.Card(VID, "Senior Python Backend-разработчик")
COLLECT = revisions.RevisionOrigin(None, "collect")
NOW = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)


def page(*, salary: str = "400", text: str = "") -> str:
    html = PAGE.replace("400&nbsp;000", f"{salary}&nbsp;000")
    return html.replace("Мы создали сервис аналитики", text) if text else html


def item(html: str, now: datetime = NOW) -> NormalizedVacancy:
    """`now` — when the page was fetched; a fixed moment keeps revisions deterministic."""
    result = hh.from_inputs(web_inputs("hh", VID, html, CARD, now))
    assert result is not None
    return result


def tg_post(text: str) -> NormalizedVacancy:
    p = TgPost(id=7, date=NOW, text=text, html=text)
    target = TelegramTarget(username="belit_jobs")
    result = post_vacancy([p], target, is_group_chat=False, is_private=False)
    assert result is not None
    return result


async def store(db, it: NormalizedVacancy, source: str = "hh") -> int:
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        text = f"{it.title}\n{it.description_text or ''}"
        result = await upsert_vacancy(s, source, it, extract_metadata(text), revision=COLLECT)
        return result.vacancy_id


async def history(db, vacancy_id: int) -> list[VacancyRevision]:
    async with db() as s:
        return list(reversed(await revisions.list_revisions(s, vacancy_id)))


async def test_salary_change_makes_one_revision(db) -> None:
    vacancy_id = await store(db, item(page()))
    await store(db, item(page(salary="450")))
    await store(db, item(page(salary="450")))  # the same again: nothing new
    (rev,) = await history(db, vacancy_id)
    assert rev.kind == "collect" and rev.edited
    assert rev.changes == {"meta.salary_from": {"old": 400000, "new": 450000}}


async def test_description_change_and_the_chain(db) -> None:
    vacancy_id = await store(db, item(page()))
    await store(db, item(page(text="Мы построили сервис аналитики")))
    await store(db, item(page(text="Мы построили сервис аналитики", salary="500")))
    first, second = await history(db, vacancy_id)
    assert set(first.changes) == {"description_text"}
    assert "построили" in first.changes["description_text"]["new"]
    # §3.4: `old` of a revision is `new` of the one before, `new` of the last — the data now.
    assert second.changes["meta.salary_from"]["old"] == 400000
    async with db() as s:
        v = await s.get_one(Vacancy, vacancy_id)
        assert v.source_metadata["salary_from"] == second.changes["meta.salary_from"]["new"]
        assert v.description_text == first.changes["description_text"]["new"]


async def test_spaces_make_no_revision(db) -> None:
    vacancy_id = await store(db, tg_post("Python developer\nRemote, full time"), "tg")
    await store(db, tg_post("Python developer\n\nRemote,  full time "), "tg")
    assert await history(db, vacancy_id) == []


async def test_parser_change_is_no_revision_but_edits_still_are(db, monkeypatch) -> None:
    """§3.5: an old parser lost the description; fixed, it fills it in — no revision. A salary
    the platform changed meanwhile is still a revision, without the description in it."""
    real = hh.parse_detail
    lost = {"description_html": None, "posting": {}}
    monkeypatch.setattr(hh, "parse_detail", lambda html: real(html) | lost)
    old = item(page())
    assert old.description_text is None
    vacancy_id = await store(db, old)
    monkeypatch.setattr(hh, "parse_detail", real)

    await store(db, item(page()))  # the fixed parser fills the description in
    assert await history(db, vacancy_id) == []
    async with db() as s:
        assert (await s.get_one(Vacancy, vacancy_id)).description_text

    await store(db, item(page(salary="450")))
    (rev,) = await history(db, vacancy_id)
    assert set(rev.changes) == {"meta.salary_from"}


async def test_without_input_data_no_revision_until_they_are_stored(db) -> None:
    plain = item(page())
    plain.inputs = None
    vacancy_id = await store(db, plain)
    await store(db, item(page(salary="450")))  # nothing to compare with: inputs stored now
    assert await history(db, vacancy_id) == []
    await store(db, item(page(salary="500")))
    (rev,) = await history(db, vacancy_id)
    assert rev.changes["meta.salary_from"] == {"old": 450000, "new": 500000}


async def test_page_followed_on_a_retry_is_no_edit(db) -> None:
    """§3.5, criterion 21: the post's page failed to open, a retry opened it — the post compared
    with the page is no revision; a later change of the page is one."""
    post = tg_post(f"Python developer https://hh.ru/vacancy/{VID}")
    where = Target("hh", VID, f"https://hh.ru/vacancy/{VID}")
    vacancy_id = await store(db, not_followed(post, where, 1, "timeout"), "tg")
    await store(db, apply_followed(post, item(page()), where), "tg")
    assert await history(db, vacancy_id) == []
    async with db() as s:
        assert (await s.get_one(Vacancy, vacancy_id)).followed_url == where.url

    await store(db, apply_followed(post, item(page(salary="450")), where), "tg")
    (rev,) = await history(db, vacancy_id)
    assert rev.edited and rev.changes == {"meta.salary_from": {"old": 400000, "new": 450000}}


async def test_extracted_fields_follow_the_text_without_a_revision(db) -> None:
    vacancy_id = await store(db, tg_post("Python developer\nЗарплата до 300 000 руб"), "tg")
    await store(db, tg_post("Python developer\nЗарплата до 350 000 руб"), "tg")
    (rev,) = await history(db, vacancy_id)
    assert set(rev.changes) == {"description_text"}  # salary_to is extracted, not the platform's
    async with db() as s:
        v = await s.get_one(Vacancy, vacancy_id)
        assert v.metadata_origin.get("salary_to") == "extracted"
        assert "tg.views" not in v.source_metadata


async def test_republishing_is_no_edit(db) -> None:
    vacancy_id = await store(db, item(page()))
    again = item(page())
    assert again.published_at is not None
    html = page().replace(again.published_at.isoformat()[:10], "2027-01-02")
    moved = item(html)
    assert moved.published_at != again.published_at
    await store(db, moved)
    (rev,) = await history(db, vacancy_id)
    assert set(rev.changes) == {"published_at"} and not rev.edited


async def test_reextract_makes_no_revision(db) -> None:
    vacancy_id = await store(db, item(page()))
    async with db.begin() as s:
        await reextract(s)
    assert await history(db, vacancy_id) == []


class Gone(Connector):
    platform = "hh"

    def __init__(self, result: NormalizedVacancy | None) -> None:
        self.result = result

    async def fetch(self, ctx):  # pragma: no cover - not used
        yield

    async def fetch_one(self, ctx, vacancy):
        if self.result is None:
            raise GoneError("hh: вакансия не найдена")
        return self.result


async def _refresh(db, vacancy_id: int, connector: Connector) -> int:
    async with db.begin() as s:
        run_id = (await enqueue_refresh(s, await s.get_one(Vacancy, vacancy_id), SETTINGS)).id
    await refresh_vacancy(
        run_id, SETTINGS, EnvSettings(), db, connector_factory=lambda _: connector
    )
    return run_id


async def test_closed_and_reopened(db) -> None:
    vacancy_id = await store(db, item(page()))
    run_id = await _refresh(db, vacancy_id, Gone(None))
    await _refresh(db, vacancy_id, Gone(None))  # already archived: nothing new
    (closed,) = await history(db, vacancy_id)
    assert (closed.kind, closed.run_id, closed.edited) == ("closed", run_id, False)
    assert closed.changes == {"is_archived": {"old": False, "new": True}}
    # Back on the platform: the old page (marked gone) parsed again means «closed».
    await _refresh(db, vacancy_id, Gone(item(page())))
    *_, reopened = await history(db, vacancy_id)
    assert reopened.kind == "refresh"
    assert reopened.changes == {"is_archived": {"old": True, "new": False}}


async def test_deleting_the_vacancy_or_the_run(db) -> None:
    vacancy_id = await store(db, item(page()))
    run_id = await _refresh(db, vacancy_id, Gone(item(page(salary="450"))))
    (rev,) = await history(db, vacancy_id)
    assert rev.run_id == run_id and rev.kind == "refresh"
    async with db.begin() as s:
        await s.execute(delete(Run).where(Run.id == run_id))
    (rev,) = await history(db, vacancy_id)
    assert rev.run_id is None
    async with db.begin() as s:
        await delete_vacancies(s, [vacancy_id], exclude=False)
    async with db() as s:
        assert await s.scalar(select(func.count()).select_from(VacancyRevision)) == 0
        assert await s.scalar(select(func.count()).select_from(VacancyInput)) == 0


async def test_input_data_are_stored_compressed(db) -> None:
    vacancy_id = await store(db, item(page()))
    async with db() as s:
        row = await s.get_one(VacancyInput, vacancy_id)
        assert len(row.data) < len(PAGE) / 3
        assert revisions.unpack(row.data)["detail"] == slim_html(page())
        count, edited_at = await revisions.summary(s, vacancy_id)
        assert (count, edited_at) == (0, None)


async def test_an_archive_page_closes_without_rewriting_the_data(db) -> None:
    vacancy_id = await store(db, item(page()))
    async with db() as s:
        before = await s.get_one(Vacancy, vacancy_id)
        old_title, old_description = before.title, before.description_text
    archived = item(page(salary="999"))
    archived.is_archived = True
    await store(db, archived)
    await store(db, archived)  # still archived: no second revision
    (closed,) = await history(db, vacancy_id)
    assert closed.kind == "closed" and not closed.edited
    async with db() as s:
        vacancy = await s.get_one(Vacancy, vacancy_id)
        assert vacancy.is_archived and vacancy.checked_at is not None
        assert (vacancy.title, vacancy.description_text) == (old_title, old_description)
