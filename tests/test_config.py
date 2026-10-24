from datetime import timedelta
from pathlib import Path

import pytest

from vacancy_aggregator.config import ConfigError, load_config, parse_config, parse_duration

REPO_SETTINGS = Path(__file__).parents[1] / "config" / "settings.yaml"


def _parse(text: str):
    return parse_config(text, Path("settings.yaml"))


def test_repo_settings_are_valid() -> None:
    loaded = load_config(REPO_SETTINGS)
    assert {s.platform for s in loaded.settings.sources} == {
        "hh",
        "talanto",
        "hirify",
        "rvc",
        "telegram",
    }


def test_keywords_override_and_extend() -> None:
    settings = _parse("""
keywords: [python, backend]
exclude_keywords: [стажёр]
sources:
  - {id: a, platform: talanto}
  - {id: b, platform: talanto, keywords: [go], extra_keywords: [rust]}
  - {id: c, platform: talanto, extra_keywords: [django, python], extra_exclude_keywords: [junior]}
""").settings
    a, b, c = settings.sources
    assert settings.keywords_for(a) == ["python", "backend"]
    assert settings.keywords_for(b) == ["go", "rust"]
    assert settings.keywords_for(c) == ["python", "backend", "django"]
    assert settings.exclude_keywords_for(c) == ["стажёр", "junior"]


def test_schedule_and_depth_defaults() -> None:
    settings = _parse("""
keywords: [python]
default_schedule: 30m
sources:
  - {id: a, platform: rvc}
  - {id: b, platform: rvc, schedule: "0 9 * * 1-5", max_age: 7d}
""").settings
    a, b = settings.sources
    assert settings.schedule_for(a) == "30m"
    assert settings.schedule_for(b) == "0 9 * * 1-5"
    assert settings.max_age_for(a) == timedelta(days=30)
    assert settings.max_age_for(b) == timedelta(days=7)


def test_hh_params_pass_through() -> None:
    source = _parse("""
keywords: [python]
sources:
  - id: hh
    platform: hh
    params: {area: [1, 2], experience: between3And6}
""").settings.sources[0]
    assert source.params.model_dump() == {
        "mode": "scrape",
        "area": [1, 2],
        "experience": "between3And6",
    }


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("keywords: []", "keywords"),
        ("keywords: [x]\ndefault_schedule: sometimes", "default_schedule"),
        ("keywords: [x]\nsources: [{id: a, platform: myspace}]", "sources.0"),
        (
            "keywords: [x]\nsources: [{id: a, platform: rvc}, {id: a, platform: hh}]",
            "duplicate source id",
        ),
        ("keywords: [x]\nsources: [{id: a, platform: telegram, url: 'http://example.com'}]", "url"),
        ("keywords: [x]\nsources: [{id: a, platform: telegram, url: '@ab'}]", "url"),
        ("keywords: [x]\nnotifications: {enabled: true}", "chat_id"),
        ("keywords: [x]\nunknown_key: 1", "unknown_key"),
        ("keywords: [x\n", "invalid YAML"),
    ],
)
def test_invalid_config(text: str, error: str) -> None:
    with pytest.raises(ConfigError) as exc_info:
        _parse(text)
    assert error in str(exc_info.value)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="file not found"):
        load_config(tmp_path / "nope.yaml")


@pytest.mark.parametrize(
    ("value", "expected"),
    [("30m", timedelta(minutes=30)), ("2h", timedelta(hours=2)), ("7d", timedelta(days=7))],
)
def test_parse_duration(value: str, expected: timedelta) -> None:
    assert parse_duration(value) == expected


@pytest.mark.parametrize("value", ["0m", "2x", "h", ""])
def test_parse_duration_invalid(value: str) -> None:
    with pytest.raises(ValueError):
        parse_duration(value)


def test_telegram_source_accepts_username() -> None:
    source = _parse("keywords: [x]\nsources: [{id: a, platform: telegram, url: '@job_python'}]")
    assert source.settings.sources[0].url == "@job_python"


def test_crawl_pace_defaults_and_overrides() -> None:
    settings = _parse("""
keywords: [python]
request_delay: [2, 5]
max_items_per_run: 100
initial_max_items: 50
sources:
  - {id: a, platform: rvc}
  - {id: b, platform: hh, request_delay: [5, 10], max_items_per_run: 20, block_resources: false}
""").settings
    a, b = settings.sources
    assert settings.request_delay_for(a) == (2, 5)
    assert settings.request_delay_for(b) == (5, 10)
    assert settings.max_items_for(a, first_run=True) == 50
    assert settings.max_items_for(a, first_run=False) == 100
    assert settings.max_items_for(b, first_run=True) == 20
    assert settings.block_resources_for(a) is True
    assert settings.block_resources_for(b) is False


@pytest.mark.parametrize("delay", ["[5, 1]", "[-1, 2]", "[1]", "[1, 2, 3]"])
def test_invalid_request_delay(delay: str) -> None:
    with pytest.raises(ConfigError, match="request_delay"):
        _parse(f"keywords: [x]\nrequest_delay: {delay}")
