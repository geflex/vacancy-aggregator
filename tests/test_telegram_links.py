import pytest

from vacancy_aggregator.connectors.telegram_links import (
    InvalidTelegramLink,
    TelegramTarget,
    parse_telegram_link,
)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://t.me/python_jobs", TelegramTarget(username="python_jobs")),
        ("t.me/python_jobs/", TelegramTarget(username="python_jobs")),
        ("https://t.me/s/python_jobs", TelegramTarget(username="python_jobs")),
        ("https://t.me/belit_jobs/1", TelegramTarget(username="belit_jobs", topic_id=1)),
        # non-standard form from the spec: /c/ + username
        ("https://t.me/c/belit_jobs/1", TelegramTarget(username="belit_jobs", topic_id=1)),
        ("https://t.me/c/1234567890/15", TelegramTarget(chat_id=1234567890, topic_id=15)),
        ("https://telegram.me/python_jobs?single", TelegramTarget(username="python_jobs")),
        ("@job_python", TelegramTarget(username="job_python")),
        (" @belit_jobs/1 ", TelegramTarget(username="belit_jobs", topic_id=1)),
    ],
)
def test_parse(url: str, expected: TelegramTarget) -> None:
    assert parse_telegram_link(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://t.me/+AbCdEf123",
        "https://t.me/joinchat/AbC",
        "https://example.com/x",
        "https://t.me/ab",
    ],
)
def test_invalid(url: str) -> None:
    with pytest.raises(InvalidTelegramLink):
        parse_telegram_link(url)


def test_post_url() -> None:
    assert TelegramTarget(username="x_jobs").post_url(5) == "https://t.me/x_jobs/5"
    assert TelegramTarget(chat_id=123).post_url(5) == "https://t.me/c/123/5"
