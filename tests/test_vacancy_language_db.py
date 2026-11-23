"""Spec 030 §7, §8: new vacancies not in an allowed language are hidden or excluded."""

from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import select
from test_pipeline import FakeConnector, item, vacancies

from vacancy_aggregator.config import EnvSettings, Settings, parse_config
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import Exclusion, Run, Vacancy, VacancyGroup
from vacancy_aggregator.domain import groups, stats
from vacancy_aggregator.domain.deletion import exclusions, remove_exclusions
from vacancy_aggregator.domain.feed import FeedFilters, base_select
from vacancy_aggregator.notify.telegram_bot import format_message, should_notify
from vacancy_aggregator.runs.pipeline import run_source

pytestmark = pytest.mark.db

FIXTURES = Path(__file__).parent / "fixtures" / "language"
POLISH = (FIXTURES / "pl.txt").read_text(encoding="utf-8")
RUSSIAN = (FIXTURES / "ru_terms.txt").read_text(encoding="utf-8")


def settings(mode: str) -> Settings:
    return parse_config(
        "keywords: [python]\n"
        f"vacancy_language: {{mode: {mode}, allowed: [ru, en]}}\n"
        "notifications: {enabled: true, chat_id: 1}\n"
        "sources: [{id: fake, platform: talanto}]",
        Path("settings.yaml"),
    ).settings


def polish(external_id: str = "pl") -> NormalizedVacancy:
    return item(external_id, "Python Developer", POLISH)


async def run(db, mode: str, *items):
    return await run_source(
        "fake",
        settings(mode),
        env=EnvSettings(),
        sessionmaker=db,
        connector_factory=lambda _: FakeConnector(list(items)),
    )


async def position(db, external_id: str) -> VacancyGroup:
    async with db() as s:
        vacancy = await s.scalar(select(Vacancy).where(Vacancy.external_id == external_id))
        assert vacancy is not None
        return await s.get_one(VacancyGroup, vacancy.group_id)


async def test_hide_mode_hides_a_new_polish_vacancy(db) -> None:
    result = await run(db, "hide", polish(), item("ru", "Python-разработчик", RUSSIAN))
    assert (result.created, result.hidden_language) == (1, 1)
    assert [v.title for v in result.new] == ["Python-разработчик"]  # not listed as new
    stored = await vacancies(db)
    assert stored["pl"].source_metadata["language"] == ["pl"]
    assert stored["ru"].source_metadata["language"] == ["ru"]
    group = await position(db, "pl")
    assert group.hidden and group.hidden_auto and group.hide_reasons == ["language"]
    assert group.hide_snapshot == {str(stored["pl"].id): {"language": ["pl"]}}
    assert not (await position(db, "ru")).hidden
    async with db() as s:
        run_row = await s.scalar(select(Run))
        assert run_row is not None and run_row.hidden_language == 1
        auto = FeedFilters(visibility="hidden", hidden_auto=True)
        assert list(await s.scalars(base_select(auto, Vacancy.external_id))) == ["pl"]
        # «Не на разрешённых»: none of the allowed, the language set (spec 030 §6.2).
        outside = FeedFilters(
            visibility="all", language=["ru", "en"], exclude=["language"], missing=["language"]
        )
        assert list(await s.scalars(base_select(outside, Vacancy.external_id))) == ["pl"]
        # Hidden by the collector, not the user: not in «Скрыто» of the day (spec 014 §5).
        day = stats.today(settings("hide"))
        rows = await stats.daily_stats(s, settings("hide"), day, day)
        assert rows[0].hidden == 0


async def test_the_summary_has_the_number_only(db) -> None:
    result = await run(db, "hide", polish())
    cfg = settings("hide").notifications
    message = format_message([result], cfg)
    assert "🈳 Скрыто по языку: 1" in message and "Python Developer" not in message
    # The number alone is not a reason to send a message without the summary (spec 038 §3.2);
    # a summary, once selected, goes after every run. (The fake connector cannot open one
    # vacancy, so the recheck of hidden ones fails here: that error is a reason of its own.)
    quiet = cfg.model_copy(update={"events": ["warnings", "errors"]})
    assert not should_notify([replace(result, status="success", error=None)], quiet)


async def test_shown_again_it_stays_shown(db) -> None:
    await run(db, "hide", polish())
    async with db.begin() as s:
        vacancy = await s.scalar(select(Vacancy))
        assert vacancy is not None
        await groups.share(s, vacancy, hidden=False)
    group = await position(db, "pl")
    assert not group.hidden and not group.hidden_auto
    await run(db, "hide", polish())  # collected again: only new ones are hidden
    assert not (await position(db, "pl")).hidden


async def test_hidden_by_the_user_is_no_longer_auto(db) -> None:
    await run(db, "hide", polish())
    async with db.begin() as s:
        vacancy = await s.scalar(select(Vacancy))
        assert vacancy is not None
        await groups.share(s, vacancy, hidden=True, hide_reasons=["language", "other"])
    group = await position(db, "pl")
    assert group.hidden and not group.hidden_auto


async def test_detect_mode_only_detects(db) -> None:
    result = await run(db, "detect", polish())
    assert (result.created, result.hidden_language) == (1, 0)
    assert not (await position(db, "pl")).hidden
    assert (await vacancies(db))["pl"].source_metadata["language"] == ["pl"]


async def test_off_mode_does_not_detect(db) -> None:
    await run(db, "off", polish())
    assert "language" not in (await vacancies(db))["pl"].source_metadata


async def test_delete_mode_excludes_with_the_reason(db) -> None:
    result = await run(db, "delete", polish(), item("ru", "Python-разработчик", RUSSIAN))
    assert (result.created, result.deleted_language) == (1, 1)
    assert set(await vacancies(db)) == {"ru"}
    async with db() as s:
        rows, total = await exclusions(s, None, None, 0, 50, reason="language")
        assert total == 1 and rows[0].external_id == "pl" and rows[0].title == "Python Developer"
        assert (await exclusions(s, None, None, 0, 50, reason="manual"))[1] == 0
        run_row = await s.scalar(select(Run))
        assert run_row is not None and run_row.deleted_language == 1
    # The next run skips it by the exclusion list, before the detector.
    again = await run(db, "delete", polish())
    assert (again.skipped, again.deleted_language) == (1, 0)
    # Removed from the list: collected and checked again.
    async with db.begin() as s:
        await remove_exclusions(s, [rows[0].id])
    assert (await run(db, "detect", polish())).created == 1


async def test_a_stored_vacancy_is_never_deleted(db) -> None:
    await run(db, "detect", polish())
    result = await run(db, "delete", polish())
    assert result.deleted_language == 0
    assert set(await vacancies(db)) == {"pl"}
    async with db() as s:
        assert await s.scalar(select(Exclusion)) is None


async def test_undetermined_is_never_hidden(db) -> None:
    result = await run(db, "hide", item("short", "Python Developer", "Remote"))
    assert result.hidden_language == 0
    assert not (await position(db, "short")).hidden
