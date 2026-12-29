from datetime import timedelta
from pathlib import Path

import pytest

from vacancy_aggregator.config import ConfigError, load_config, parse_config, parse_duration

REPO_SETTINGS = Path(__file__).parents[1] / "config" / "settings.yaml"


def _parse(text: str):
    return parse_config(text, Path("settings.yaml"))


def test_repo_settings_are_valid() -> None:
    """The user edits this file: only «parses without errors» is checked (CLAUDE.md)."""
    load_config(REPO_SETTINGS)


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
    params: {area: [1, 2], experience: between3And6, search_field: [name]}
    param_presets: [{area: [3]}, {text: python}]
""").settings.sources[0]
    common = {"experience": "between3And6", "search_field": ["name"]}
    assert source.search_params() == [  # typed fields left out in a preset keep the common value
        {"area": [3], **common},
        {"area": [1, 2], **common, "text": "python"},
    ]


def test_presets_lay_over_params() -> None:
    source = _parse("""
keywords: [python]
sources:
  - id: rvc
    platform: rvc
    params: {countries: [BY], size: 15}
    param_presets:
      - {jobFunction: Back-end Development, keyCompetency: Python}
      - {jobFunction: Data Engineering, size: null}
""").settings.sources[0]
    assert source.search_params() == [
        {"countries": ["BY"], "size": 15, "jobFunction": "Back-end Development",
         "keyCompetency": "Python"},
        {"countries": ["BY"], "jobFunction": "Data Engineering"},
    ]  # fmt: skip


def test_notification_template_run_digest_and_sets() -> None:
    settings = _parse("""
keywords: [x]
notifications:
  enabled: true
  chat_id: 1
  template: "{{ totals.new }}"
  run: {enabled: false, manual: false}
  digest: {enabled: true, schedule: "2h"}
  all_max_items: 3
  sets: [{id: 2, max_items: 5}, {id: 4}]
  dedupe_sets: false
""").settings.notifications
    assert settings.template == "{{ totals.new }}"
    assert settings.run.enabled is False and settings.run.manual is False
    assert settings.digest.enabled is True and settings.digest.schedule == "2h"
    assert settings.all_max_items == 3
    assert [(s.id, s.max_items) for s in settings.sets] == [(2, 5), (4, 10)]
    assert settings.dedupe_sets is False

    defaults = _parse("keywords: [x]").settings.notifications
    assert "{{ v.line }}" in defaults.template  # the built-in compact template
    assert defaults.run.enabled is True and defaults.run.manual is True
    assert defaults.digest.enabled is False and defaults.digest.schedule == "0 9 * * *"
    assert defaults.all_max_items == 10
    assert defaults.sets == []
    assert defaults.dedupe_sets is True


def test_a_broken_template_is_a_config_error() -> None:
    with pytest.raises(ConfigError) as exc_info:
        _parse("keywords: [x]\nnotifications: {template: '{{ totals.new '}")
    assert "invalid notification template" in exc_info.value.errors[0]


def test_old_notification_keys_are_warnings() -> None:
    loaded = _parse("""
keywords: [x]
notifications:
  enabled: true
  chat_id: 1
  events: [summary, errors]
  mode: changes
  max_items: 10
  notify_manual_runs: true
""")
    assert sorted(loaded.warnings) == [
        "notifications.events: неизвестный ключ, игнорируется",
        "notifications.max_items: неизвестный ключ, игнорируется",
        "notifications.mode: неизвестный ключ, игнорируется",
        "notifications.notify_manual_runs: неизвестный ключ, игнорируется",
    ]
    assert loaded.settings.notifications.run.manual is True


def test_notification_set_twice_is_an_error() -> None:
    with pytest.raises(ConfigError) as exc_info:
        _parse("keywords: [x]\nnotifications: {sets: [{id: 1}, {id: 1}]}")
    assert "listed twice" in exc_info.value.errors[0]


def test_unknown_keys_are_warnings() -> None:
    loaded = _parse("""
keywords: [x]
shedule: 2h
dedup: {similarity_threshold: 0.5, typo: 1}
sources:
  - {id: rvc, platform: rvc, param_variations: [], params: {anything: 1}}
""")
    assert sorted(loaded.warnings) == [
        "dedup.typo: неизвестный ключ, игнорируется",
        "shedule: неизвестный ключ, игнорируется",
        "sources.0.param_variations: неизвестный ключ, игнорируется",
    ]
    assert loaded.settings.dedup.similarity_threshold == 0.5
    assert "shedule" in loaded.document  # the file is not changed


def test_unknown_keys_do_not_hide_real_errors() -> None:
    with pytest.raises(ConfigError) as exc_info:
        _parse("keywords: [x]\nshedule: 2h\ndefault_schedule: sometimes")
    [error] = exc_info.value.errors  # the unknown key is not reported as an error
    assert error.startswith("default_schedule:")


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
  - {id: b, platform: hh, request_delay: [5, 10], max_items_per_run: 20, block_resources: true}
""").settings
    a, b = settings.sources
    assert settings.request_delay_for(a) == (2, 5)
    assert settings.request_delay_for(b) == (5, 10)
    assert settings.max_items_for(a, first_run=True) == 50
    assert settings.max_items_for(a, first_run=False) == 100
    assert settings.max_items_for(b, first_run=True) == 20
    assert settings.block_resources_for(a) is False  # off by default (spec 003 §4)
    assert settings.block_resources_for(b) is True


@pytest.mark.parametrize("delay", ["[5, 1]", "[-1, 2]", "[1]", "[1, 2, 3]"])
def test_invalid_request_delay(delay: str) -> None:
    with pytest.raises(ConfigError, match="request_delay"):
        _parse(f"keywords: [x]\nrequest_delay: {delay}")


def test_search_urls_per_preset() -> None:
    from vacancy_aggregator.connectors.registry import search_urls

    settings = _parse("""
keywords: [python]
sources:
  - {id: rvc, platform: rvc, params: {countries: [BY]}, param_presets: [{keyCompetency: Python}]}
  - {id: talanto, platform: talanto}
  - {id: tg, platform: telegram, url: '@python_jobs'}
""").settings
    rvc, talanto, tg = settings.sources
    assert search_urls(rvc) == [
        ("keyCompetency: Python", "https://app.rvc.global/jobs?countries=BY&keyCompetency=Python")
    ]
    assert search_urls(talanto) == [("выдача", "https://talanto.work/")]
    assert search_urls(tg) == []


def test_vacancy_language_defaults_hide_ru_en() -> None:
    """Spec 030 §5: without the block — hide, [ru, en], 20 %."""
    language = parse_config("keywords: [python]", Path("s.yaml")).settings.vacancy_language
    assert (language.mode, language.allowed, language.min_share) == ("hide", ["ru", "en"], 0.2)


@pytest.mark.parametrize(
    "block",
    [
        "{mode: hide, allowed: []}",  # would hide everything
        "{mode: delete, allowed: []}",
        "{allowed: [ru, xx]}",  # not a code of the detector
        "{min_share: 0.7}",
    ],
)
def test_vacancy_language_is_validated(block: str) -> None:
    with pytest.raises(ConfigError, match="vacancy_language"):
        parse_config(f"keywords: [python]\nvacancy_language: {block}", Path("s.yaml"))


def test_vacancy_language_codes_are_normalized() -> None:
    text = "keywords: [python]\nvacancy_language: {mode: detect, allowed: [RU, ru]}"
    assert parse_config(text, Path("s.yaml")).settings.vacancy_language.allowed == ["ru"]


def test_telegram_follows_all_supported_platforms_unless_overridden() -> None:
    settings = _parse("""
keywords: [python]
sources:
  - {id: all, platform: telegram, url: '@python_jobs'}
  - {id: some, platform: telegram, url: '@other_jobs', follow_links: [hh]}
  - {id: none, platform: telegram, url: '@more_jobs', follow_links: []}
""").settings
    default, some, disabled = settings.sources
    assert set(default.follow_links) == {
        "hh",
        "habr",
        "getmatch",
        "geekjob",
        "hirehi",
        "rvc",
        "talanto",
        "hirify",
        "telegraph",
    }
    assert some.follow_links == ["hh"]
    assert disabled.follow_links == []


def test_cv_order() -> None:
    base = "keywords: [python]\nsources: [{id: example, platform: talanto}]\n"
    assert _parse(base).settings.ranking.cv_order == "specialization_first"
    ranking = _parse(
        base + "ranking: {cv_order: skills_first, soften_few_skills: false}"
    ).settings.ranking
    assert ranking.cv_order == "skills_first" and not ranking.soften_few_skills
    with pytest.raises(ConfigError):
        _parse(base + "ranking: {cv_order: unknown}")
