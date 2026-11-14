from vacancy_aggregator.config.models import NotificationSettings
from vacancy_aggregator.notify.telegram_bot import MAX_LENGTH, format_message, should_notify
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


def test_modes() -> None:
    quiet, new, failed = result(), result(created=2), result(status="failed", error="x")
    assert should_notify([quiet], cfg(mode="always"))
    assert not should_notify([quiet], cfg(mode="changes"))
    assert should_notify([new], cfg(mode="changes"))
    assert should_notify([failed], cfg(mode="changes"))
    assert not should_notify([new], cfg(mode="errors"))
    assert should_notify([new, failed], cfg(mode="errors"))
    assert not should_notify([new], NotificationSettings(enabled=False))


def test_auto_links_are_a_change() -> None:
    linked = result()
    linked.auto_linked = 2
    assert should_notify([linked], cfg(mode="changes"))
    assert "Автоматически слинковано: 2" in format_message([linked], cfg())
    assert "слинковано" not in format_message([result(created=1)], cfg())


def test_returned_positions_are_a_change_counted_only() -> None:
    back = result()
    back.returned = 3
    assert should_notify([back], cfg(mode="changes"))
    assert not should_notify([back], cfg(mode="errors"))
    message = format_message([back], cfg())
    assert "Вернулись после скрытия: 3" in message
    assert "Вернулись" not in format_message([result(created=1)], cfg())


def test_manual_runs_can_be_muted() -> None:
    manual = result(created=1, trigger="manual")
    assert should_notify([manual], cfg())
    assert not should_notify([manual], cfg(notify_manual_runs=False))
    assert should_notify([manual, result(created=1)], cfg(notify_manual_runs=False))


def test_message_lists_sources_errors_and_new_items() -> None:
    items = [
        NewVacancy(i, f"Dev <{i}>", "Acme", "от 1 000 USD", f"https://x/{i}") for i in range(5)
    ]
    text = format_message(
        [result(created=5, new=items), result("tg", "failed", error="нет доступа к @x")],
        cfg(max_items=2),
    )
    assert "новых 5" in text
    assert "✅ <b>HH</b> — новых 5, обновлено 1" in text
    assert "❌ <b>TG</b> — нет доступа к @x" in text
    assert '<a href="https://x/0">Dev &lt;0&gt;</a> — Acme — от 1 000 USD' in text
    assert "https://x/2" not in text
    assert "… и ещё 3" in text


def test_message_fits_telegram_limit() -> None:
    items = [NewVacancy(i, "x" * 300, "Acme", None, f"https://x/{i}") for i in range(50)]
    text = format_message([result(created=50, new=items)], cfg(max_items=50))
    assert len(text) <= MAX_LENGTH
    assert "… и ещё" in text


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
