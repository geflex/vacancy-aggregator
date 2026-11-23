from vacancy_aggregator.config.models import NotificationSettings
from vacancy_aggregator.domain.notification_sets import SetSummary, SummaryItem
from vacancy_aggregator.notify.telegram_bot import (
    MAX_LENGTH,
    format_message,
    should_notify,
    split_message,
)
from vacancy_aggregator.runs.pipeline import NewVacancy, RunResult, format_salary


def result(source="hh", status="success", created=0, trigger="schedule", error=None, new=()):
    return RunResult(
        run_id=1,
        source_id=source,
        source_name=source.upper(),
        trigger=trigger,
        status=status,
        created=created,
        updated=1,
        error=error,
        new=list(new),
    )


def cfg(**kw) -> NotificationSettings:
    return NotificationSettings(enabled=True, chat_id=1, **kw)


def test_events_replace_the_old_mode() -> None:
    quiet, new, failed = result(), result(created=2), result(status="failed", error="x")
    partial, busy = result(status="partial", error="p"), result(status="busy")
    # Summary is sent after every run, even a quiet one (spec 038 §3.2).
    assert should_notify([quiet], cfg())
    assert not should_notify([quiet], cfg(events=["warnings", "errors"]))
    assert should_notify([new], cfg())
    assert should_notify([partial], cfg(events=["warnings"]))
    assert not should_notify([partial], cfg(events=["errors"]))
    assert should_notify([busy], cfg(events=["warnings"]))
    assert should_notify([failed], cfg(events=["errors"]))
    assert not should_notify([failed], cfg(events=["warnings"]))
    assert not should_notify([failed], cfg(events=[]))
    assert not should_notify([new], NotificationSettings(enabled=False))


def test_auto_links_and_returned_positions_are_counted() -> None:
    linked = result()
    linked.auto_linked = 2
    assert "Автоматически слинковано: 2" in format_message([linked], cfg())
    assert "слинковано" not in format_message([result(created=1)], cfg())

    back = result()
    back.returned = 3
    message = format_message([back], cfg())
    assert "Вернулись после скрытия: 3" in message
    assert "Вернулись" not in format_message([result(created=1)], cfg())


def test_manual_runs_are_a_permission() -> None:
    manual = result(created=1, trigger="manual")
    assert should_notify([manual], cfg())
    assert not should_notify([manual], cfg(events=["summary", "warnings", "errors"]))
    assert should_notify([manual, result(created=1)], cfg(events=["summary", "warnings", "errors"]))


def test_details_follow_the_selected_events() -> None:
    failed = result(status="failed", error="boom")
    assert "❌ <b>HH</b> — ошибка: boom" in format_message([failed], cfg())
    assert "boom" not in format_message([failed], cfg(events=["summary"]))
    partial = result(status="partial", error="немного сломалось")
    assert "немного сломалось" in format_message([partial], cfg())
    assert "немного сломалось" not in format_message([partial], cfg(events=["summary", "errors"]))


def test_message_lists_sources_and_sets() -> None:
    items = [
        NewVacancy(i, f"Dev <{i}>", "Acme", "от 1 000 USD", f"https://x/{i}") for i in range(5)
    ]
    sets = [
        SetSummary(
            name="Python",
            count=5,
            available=3,
            items=[SummaryItem(0, 87), SummaryItem(1, None)],
        ),
        SetSummary(name="Все", count=5, available=0),
    ]
    text = format_message([result(created=5, new=items)], cfg(), sets)
    assert "новых 5" in text
    assert "✅ <b>HH</b> — новых 5, обновлено 1" in text
    assert "<b>Python</b> — 5" in text
    assert '<a href="https://x/0">Dev &lt;0&gt;</a> — Acme — от 1 000 USD' in text
    assert "• 87% — " in text
    assert '• <a href="https://x/1">' in text  # no score: no percent
    assert "… и ещё 1" in text
    assert "<b>Все</b> — 5" in text
    assert "Все подходящие вакансии показаны выше" in text


def test_set_block_counts_deduped_and_limited() -> None:
    sets = [SetSummary(name="A", count=4, available=1, items=[])]
    text = format_message([result()], cfg(), sets)
    assert "<b>A</b> — 4" in text
    assert "… и ещё 1" in text  # the port is 0: available but not listed
    assert "показаны выше" not in text


def test_without_summary_only_selected_blocks_are_sent() -> None:
    results = [
        result(status="partial", error="p"),
        result(source="tg", status="failed", error="boom"),
        result(source="x", created=3),
    ]
    text = format_message(results, cfg(events=["warnings", "errors"]))
    assert "<b>Предупреждения</b>" in text
    assert "⚠️ <b>HH</b> — новых 0, обновлено 1 (p)" in text
    assert "<b>Ошибки</b>" in text
    assert "❌ <b>TG</b> — ошибка: boom" in text
    assert "Сбор вакансий" not in text


def test_long_message_is_split_into_telegram_parts() -> None:
    items = [NewVacancy(i, "x" * 300, "Acme", None, f"https://x/{i}") for i in range(50)]
    sets = [
        SetSummary(
            name="Все",
            count=50,
            available=50,
            items=[SummaryItem(i, None) for i in range(50)],
        )
    ]
    text = format_message([result(created=50, new=items)], cfg(), sets)
    parts = split_message(text)
    assert len(parts) > 1
    assert all(len(part) <= MAX_LENGTH for part in parts)
    assert "\n".join(parts) == text


def test_long_line_is_shortened() -> None:
    parts = split_message("x" * (MAX_LENGTH + 10))
    assert len(parts) == 1
    assert len(parts[0]) == MAX_LENGTH
    assert parts[0].endswith("…")


def test_format_salary() -> None:
    assert format_salary({}) is None
    assert (
        format_salary({"salary_from": 1000, "salary_to": 2000, "salary_currency": "USD"})
        == "1 000–2 000 USD"
    )
    assert format_salary({"salary_from": 3000, "salary_currency": "EUR"}) == "от 3 000 EUR"
    assert format_salary({"salary_to": 80000, "salary_currency": "RUB"}) == "до 80 000 RUB"
    assert (
        format_salary(
            {"salary_from": 40, "salary_to": 40, "salary_currency": "USD", "salary_period": "hour"}
        )
        == "40 USD/час"
    )
