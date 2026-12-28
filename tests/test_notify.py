"""Spec 039: the batch permission and the template message of a run."""

from vacancy_aggregator.config.models import NotificationRun, NotificationSettings
from vacancy_aggregator.domain.run_lists import format_salary
from vacancy_aggregator.notify.telegram_bot import should_notify
from vacancy_aggregator.runs.pipeline import RunResult


def result(source="hh", status="success", created=0, trigger="schedule", error=None):
    return RunResult(
        run_id=1,
        source_id=source,
        source_name=source.upper(),
        trigger=trigger,
        status=status,
        created=created,
        error=error,
    )


def cfg(**kw) -> NotificationSettings:
    return NotificationSettings(enabled=True, chat_id=1, **kw)


def test_a_quiet_run_is_allowed_but_not_sent() -> None:
    quiet = result()
    # The permission is not content: whether anything is sent is the template's business.
    assert should_notify([quiet], cfg())
    assert not should_notify([], cfg())
    assert not should_notify([quiet], NotificationSettings(enabled=False, chat_id=1))


def test_run_messages_can_be_turned_off() -> None:
    run = result(created=1)
    off = cfg(run=NotificationRun(enabled=False))
    assert not should_notify([run], off)
    assert should_notify([run], cfg())  # the digest is unaffected, but run messages are on


def test_manual_runs_are_a_permission() -> None:
    manual = result(created=1, trigger="manual")
    cli = result(created=1, trigger="cli")
    scheduled = result(created=1)
    quiet = NotificationRun(enabled=True, manual=False)
    assert should_notify([manual], cfg())
    assert not should_notify([manual], cfg(run=quiet))
    assert not should_notify([manual, cli], cfg(run=quiet))
    assert should_notify([manual, scheduled], cfg(run=quiet))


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
