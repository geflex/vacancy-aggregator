"""Commands, chat limits and feed review rules (specs 045 §4.1, 052 §6.1, 055)."""

from pathlib import Path

import pytest

from vacancy_aggregator.llm.config import (
    ChatCommand,
    ChatLimits,
    LlmConfig,
    LlmConfigError,
    parse_config,
)
from vacancy_aggregator.llm.store import LlmStore, config_data

PROVIDERS = [
    {"id": "p", "protocol": "anthropic"},
    {"id": "moonshot", "protocol": "openai", "base_url": "https://api.moonshot.ai/v1"},
]


def _config(commands: list[dict], **extra) -> LlmConfig:
    return parse_config({"providers": PROVIDERS, "commands": commands, **extra})


def test_good_command() -> None:
    config = _config([{"id": "c1", "kind": "prompt", "prompt": "builtin.chat"}])
    assert config.command("c1") is not None
    assert config.limits == ChatLimits()


def test_profile_extra_is_a_context_block() -> None:
    config = _config(
        [
            {
                "id": "c1",
                "kind": "prompt",
                "prompt": "builtin.chat",
                "context": ["vacancy", "resume", "draft", "profile-extra"],
            }
        ]
    )
    command = config.command("c1")
    assert command is not None
    assert command.context == ["vacancy", "resume", "draft", "profile-extra"]


def test_feed_review_rules_live_in_the_command() -> None:
    command = ChatCommand(
        id="feed-review",
        kind="feed_review",
        provider="moonshot",
        model="kimi",
        steps={
            "triage": {"prompt": "builtin.feed-review.triage"},
            "decide": {"prompt": "builtin.feed-review.decide"},
        },
        review={
            "max_items": 20,
            "skip_reviewed": False,
            "no_tailor_platforms": ["hh", "telegram"],
            "confirm": {"delete": False},
        },
    )
    config = _config([command.model_dump()])
    saved = config_data(config)["commands"][0]
    assert saved["review"]["max_items"] == 20
    assert saved["review"]["confirm"]["delete"] is False
    assert saved["review"]["confirm"]["hide"] is True


def test_feed_review_rules_are_only_for_feed_review() -> None:
    with pytest.raises(LlmConfigError, match="review — только у kind=feed_review"):
        _config(
            [
                {
                    "id": "t1",
                    "kind": "tailor",
                    "provider": "p",
                    "model": "m",
                    "review": {"max_items": 10},
                }
            ]
        )
    with pytest.raises(LlmConfigError, match="неизвестные платформы"):
        _config(
            [
                {
                    "id": "feed-review",
                    "kind": "feed_review",
                    "provider": "p",
                    "model": "m",
                    "steps": {
                        "triage": {"prompt": "x"},
                        "decide": {"prompt": "y"},
                    },
                    "review": {"no_tailor_platforms": ["nope"]},
                }
            ]
        )


def test_errors_are_all_reported() -> None:
    data = {
        "providers": PROVIDERS,
        "commands": [
            {"id": "clear", "kind": "prompt", "prompt": "builtin.chat"},
            {"id": "b", "kind": "prompt"},
            {
                "id": "c",
                "kind": "tailor",
                "provider": "p",
                "model": "m",
                "prompt": "builtin.chat",
                "context": ["resume"],
            },
            {
                "id": "d",
                "kind": "prompt",
                "prompt": "builtin.chat",
                "lang": "en",
            },
            {
                "id": "e",
                "kind": "prompt",
                "prompt": "builtin.chat",
                "context": ["vacancy", "vacancy"],
            },
            {"id": "memory", "kind": "prompt", "prompt": "builtin.chat"},
            {"id": "profile-extra", "kind": "prompt", "prompt": "builtin.chat"},
            {
                "id": "f",
                "kind": "prompt",
                "prompt": "builtin.chat",
                "context": ["vacancy", "resume", "draft", "profile-extra", "resume"],
            },
        ],
    }
    with pytest.raises(LlmConfigError) as exc:
        parse_config(data)
    errors = "\n".join(exc.value.errors)
    assert "id зарезервирован" in errors
    assert "нужен prompt" in errors
    assert "не задаётся prompt" in errors
    assert "context — только у kind=prompt" in errors
    assert "только у kind=cover_letter" in errors
    assert "блоки не повторяются" in errors
    assert "не больше четырёх блоков" in errors


def test_missing_prompt_is_a_store_error(tmp_path: Path) -> None:
    path = tmp_path / "llm.yaml"
    path.write_text(
        "providers: []\ncommands:\n  - id: c1\n    kind: prompt\n    prompt: missing\n",
        encoding="utf-8",
    )
    store = LlmStore(path)
    assert store.load() == LlmConfig()
    assert any("нет промпта 'missing'" in e for e in store.errors)


def test_empty_limits() -> None:
    with pytest.raises(LlmConfigError, match="history_chars"):
        parse_config({"providers": [], "commands": [], "limits": {"history_chars": 0}})


def test_missing_file_is_empty(tmp_path: Path) -> None:
    store = LlmStore(tmp_path / "llm.yaml")
    assert store.load() == LlmConfig()
    assert store.errors == []
    assert store.version()


def test_store_keeps_last_valid_version(tmp_path: Path) -> None:
    path = tmp_path / "llm.yaml"
    path.write_text(
        "providers: []\ncommands:\n  - id: l1\n    kind: cover_letter\n"
        "    provider: p\n    model: m\n    lang: en\nproviders2: []\n",
        encoding="utf-8",
    )
    # The extra key is an error: the store keeps the last valid config (none yet).
    store = LlmStore(path)
    store.load()
    assert store.errors


def test_save_keeps_comments_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "llm.yaml"
    path.write_text(
        "# keep me\nproviders:\n  - id: p\n    protocol: anthropic\ncommands:\n"
        "  - id: l1\n    kind: cover_letter\n    provider: p\n    model: m\n    lang: en\n",
        encoding="utf-8",
    )
    store = LlmStore(path)
    config = store.load()
    commands = [
        *config.commands,
        ChatCommand(id="c2", kind="prompt", prompt="builtin.chat"),
    ]
    updated = config.model_copy(
        update={"commands": commands, "limits": ChatLimits(history_chars=5)}
    )
    store.save(config_data(updated))
    text = path.read_text(encoding="utf-8")
    assert "# keep me" in text
    reloaded = LlmStore(path).load()
    assert reloaded.command("c2") is not None
    assert reloaded.limits.history_chars == 5
    assert "lang: en" in text


def test_repository_llm_yaml_is_readable() -> None:
    """Only that the shipped file parses: its content is the user's to change."""
    store = LlmStore(Path(__file__).parents[1] / "config" / "llm.yaml")
    assert store.load().commands
    assert store.errors == []
