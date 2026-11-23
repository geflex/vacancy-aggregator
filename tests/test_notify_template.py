"""Spec 039 §5: the Jinja template, its context filters and Telegram splitting."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from jinja2 import UndefinedError

from vacancy_aggregator.config.templates import DEFAULT_TEMPLATE, visible_text
from vacancy_aggregator.domain.notification_context import (
    NotificationContext,
    NotificationVacancy,
    RunInfo,
    SetBlock,
    Totals,
)
from vacancy_aggregator.notify.template import (
    SyntheticSample,
    is_empty,
    render,
    split_message,
    synthetic_context,
)

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def vacancy(id: int, title: str, **kw: Any) -> NotificationVacancy:
    return NotificationVacancy(
        vacancy_id=id,
        kind=kw.pop("kind", "new"),
        title=title,
        url=kw.pop("url", f"https://example.com/{id}"),
        company=kw.pop("company", "Acme"),
        salary=kw.pop("salary", "от 1 000 USD"),
        source_id="hh",
        source_name="hh.ru",
        auto_linked=kw.pop("auto_linked", False),
        reason=kw.pop("reason", "none"),
        published_at=kw.pop("published_at", NOW),
        first_seen_at=NOW,
        changed_at=NOW,
        position=id,
        score=kw.pop("score", None),
    )


def context(**kw: Any) -> NotificationContext:
    return NotificationContext(
        kind=kw.pop("kind", "run"),
        runs=kw.pop("runs", []),
        new_sets=kw.pop("new_sets", []),
        updated=kw.pop("updated", []),
        returned=kw.pop("returned", []),
        not_in_sets=kw.pop("not_in_sets", []),
        totals=kw.pop("totals", Totals()),
        warnings=kw.pop("warnings", []),
        errors=kw.pop("errors", []),
        period_start=kw.pop("period_start", None),
        period_end=kw.pop("period_end", None),
        now=NOW,
    )


def test_link_escapes_the_title_and_the_url() -> None:
    item = vacancy(1, "Dev <b>&", url='https://x.test/?a="1"&b=2')
    # The link is Markup: autoescaping does not double it, but its parts are escaped.
    assert str(item.link) == (
        '<a href="https://x.test/?a=&#34;1&#34;&amp;b=2">Dev &lt;b&gt;&amp;</a>'
    )
    plain = vacancy(2, "Dev", url=None)
    assert str(plain.link) == "Dev"


def test_the_default_template_lists_the_sets_and_the_totals() -> None:
    items = [vacancy(1, "Python dev", score=87), vacancy(2, "Data engineer", score=None)]
    ctx = context(
        new_sets=[SetBlock(id=None, name="Все", count=5, available=3, max_items=2, items=items)],
        totals=Totals(new=5, updated=2, returned=1, auto_linked=1, not_in_sets=2),
    )
    text = render(DEFAULT_TEMPLATE, ctx)
    assert "<b>Все</b> — 5" in text
    assert '• 87% — <a href="https://example.com/1">Python dev</a> — Acme — от 1 000 USD' in text
    assert '• <a href="https://example.com/2">Data engineer</a>' in text  # no score
    assert "… и ещё 1" in text
    assert "↻ Обновлено: 2" in text
    assert "↩️ Вернулись после скрытия: 1" in text
    assert "🔗 Автоматически слинковано: 1" in text
    assert "Не в наборах: 2" in text


def test_the_default_template_shows_the_period_of_a_digest() -> None:
    ctx = context(
        kind="digest",
        new_sets=[
            SetBlock(
                id=None,
                name="Все",
                count=1,
                available=1,
                max_items=10,
                items=[vacancy(1, "Python dev", score=None)],
            )
        ],
        totals=Totals(new=1),
        period_start=NOW - timedelta(days=1),
        period_end=NOW,
    )
    text = render(DEFAULT_TEMPLATE, ctx)
    assert "<b>Дайджест вакансий</b>: 22.11.2026 12:00 — 23.11.2026 12:00" in text


def test_a_quiet_run_renders_nothing() -> None:
    assert is_empty(render(DEFAULT_TEMPLATE, context()))
    assert is_empty(render("", context()))
    assert is_empty(render("  \n <b></b> &nbsp; ", context()))


def test_warnings_and_errors_are_listed() -> None:
    run = RunInfo(
        id=1,
        source_id="hh",
        source_name="hh.ru",
        status="partial",
        trigger="schedule",
        created=0,
        updated=0,
        returned=0,
        auto_linked=0,
        hidden_language=0,
        deleted_language=0,
        error="немного сломалось",
        finished_at=NOW,
    )
    text = render(DEFAULT_TEMPLATE, context(warnings=[run]))
    assert "<b>Предупреждения</b>" in text
    assert "⚠️ <b>hh.ru</b> — немного сломалось" in text
    failed = RunInfo(**{**run.__dict__, "status": "failed", "error": "boom"})
    text = render(DEFAULT_TEMPLATE, context(errors=[failed]))
    assert "<b>Ошибки</b>" in text and "❌ <b>hh.ru</b> — boom" in text


def test_an_unknown_variable_is_an_error() -> None:
    with pytest.raises(UndefinedError):
        render("{{ no_such_field }}", context())


def test_sort_by_and_limit_filters() -> None:
    old = vacancy(1, "old", published_at=NOW - timedelta(days=2))
    new = vacancy(2, "new", published_at=NOW)
    no_date = vacancy(3, "none", published_at=None)
    ctx = context(updated=[old, new, no_date])
    text = render(
        "{% for v in updated|sort_by('published_at', reverse=True) %}{{ v.title }};{% endfor %}",
        ctx,
    )
    assert text == "new;old;none;"
    text = render("{% for v in updated|limit(2) %}{{ v.title }};{% endfor %}", ctx)
    assert text == "old;new;"


def test_items_carry_everything_after_dedup_and_the_template_limits() -> None:
    items = [vacancy(i, f"v{i}", score=None) for i in range(5)]
    ctx = context(
        new_sets=[SetBlock(id=1, name="A", count=5, available=5, max_items=2, items=items)]
    )
    text = render("{% for v in new_sets[0].items|limit(3) %}{{ v.title }}{% endfor %}", ctx)
    assert text == "v0v1v2"


def test_visible_text_drops_tags_entities_and_spaces() -> None:
    assert visible_text("<b> Привет </b>&nbsp;") == "Привет"
    assert visible_text("<b></b> \n") == ""


def test_long_message_is_split_by_lines() -> None:
    text = "\n".join("x" * 300 for _ in range(50))
    parts = split_message(text)
    assert len(parts) > 1
    assert all(len(part) <= 4096 for part in parts)
    assert "\n".join(parts) == text


def test_a_long_line_is_shortened() -> None:
    parts = split_message("x" * 5000)
    assert len(parts) == 1
    assert len(parts[0]) == 4096 and parts[0].endswith("…")


def test_tags_are_closed_and_reopened_between_parts() -> None:
    lines = ["<b>line 0 " + "x" * 2000, "line 1 " + "y" * 2000, "line 2 " + "z" * 2000]
    lines += ["</b>", "after"]
    parts = split_message("\n".join(lines), limit=3000)
    assert len(parts) > 1
    assert all(part.count("<b>") == part.count("</b>") for part in parts)
    assert all(len(part) <= 3000 for part in parts)
    assert parts[-1].endswith("after")


def test_synthetic_context_renders_for_preview() -> None:
    for sample in SyntheticSample:
        text = render(DEFAULT_TEMPLATE, synthetic_context("run", sample))
        if sample is SyntheticSample.empty:
            assert is_empty(text)
        else:
            assert not is_empty(text)
    for sample in SyntheticSample:
        # The digest header and its placeholder are visible text even without data (041 §3).
        assert not is_empty(render(DEFAULT_TEMPLATE, synthetic_context("digest", sample)))


def test_full_sample_covers_every_event_and_none_value() -> None:
    ctx = synthetic_context("run", SyntheticSample.full)
    assert ctx.warnings and ctx.errors
    assert {item.reason for item in ctx.not_in_sets} == {"deleted", "hidden", "linked", "filtered"}
    assert any(item.vacancy_id is None for item in ctx.not_in_sets)
    assert any(item.auto_linked for item in ctx.not_in_sets)
    items = [item for block in ctx.new_sets for item in block.items]
    optional = (
        [item.company for item in items]
        + [item.salary for item in items]
        + [item.url for item in items]
        + [item.published_at for item in items]
        + [item.first_seen_at for item in items]
    )
    assert None in optional
    assert any(item.score is None for item in items)
    assert any(run.finished_at is None for run in ctx.runs)
    text = render(DEFAULT_TEMPLATE, ctx)
    assert "<b>Предупреждения</b>" in text and "<b>Ошибки</b>" in text
    assert "🔗 Автоматически слинковано" in text and "Не в наборах: 4" in text


def test_failures_sample_makes_the_failures_preset_non_empty() -> None:
    ctx = synthetic_context("run", SyntheticSample.failures)
    assert not ctx.new_sets and not ctx.updated and not ctx.returned
    text = render(DEFAULT_TEMPLATE, ctx)
    assert "<b>Предупреждения</b>" in text and "<b>Ошибки</b>" in text
    assert not is_empty(text)


def test_many_sample_is_large() -> None:
    ctx = synthetic_context("run", SyntheticSample.many)
    assert ctx.totals.new >= 50
    assert sum(len(block.items) for block in ctx.new_sets) >= 50
    assert sum(block.count for block in ctx.new_sets) > sum(
        len(block.items) for block in ctx.new_sets
    )


def test_the_digest_header_is_rendered_without_data_but_a_quiet_run_is_empty() -> None:
    digest = render(DEFAULT_TEMPLATE, context(kind="digest", period_start=NOW, period_end=NOW))
    assert "<b>Дайджест вакансий</b>" in digest
    assert "Никаких изменений." in digest
    assert not is_empty(digest)
    assert is_empty(render(DEFAULT_TEMPLATE, context()))


def test_the_default_template_has_no_blank_lines() -> None:
    text = render(DEFAULT_TEMPLATE, synthetic_context("run", SyntheticSample.full))
    assert not text.startswith("\n")
    assert "\n\n" not in text
