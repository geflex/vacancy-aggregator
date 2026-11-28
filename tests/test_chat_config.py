"""`chat.yaml` (spec 045 §4.1, spec 050 §4.3): parsing, checks and the store."""

from pathlib import Path

import pytest

from vacancy_aggregator.chat.config import (
    ChatCommand,
    ChatConfig,
    ChatConfigError,
    ChatLimits,
    config_data,
    parse_chat_config,
)
from vacancy_aggregator.chat.store import ChatConfigStore

GOOD = """
commands:
  - id: c1
    name: Команда
    kind: prompt
    prompt: builtin.cover-letter
    context: [vacancy, draft]
  - id: t1
    kind: tailor
  - id: l1
    kind: cover_letter
    lang: en
  - id: i1
    kind: interview
    preset: ip
limits:
  history_chars: 1000
  vacancy_chars: 2000
  resume_chars: 3000
  draft_chars: 4000
"""


def test_good_file() -> None:
    config = parse_chat_config(
        {"commands": [{"id": "c1", "kind": "prompt", "prompt": "builtin.cover-letter"}]}
    )
    assert config.command("c1") is not None
    assert config.limits == ChatLimits()


def test_profile_extra_is_a_context_block() -> None:
    config = parse_chat_config(
        {
            "commands": [
                {
                    "id": "c1",
                    "kind": "prompt",
                    "prompt": "builtin.cover-letter",
                    "context": ["vacancy", "resume", "draft", "profile-extra"],
                }
            ]
        }
    )
    assert config.command("c1").context == [  # type: ignore[union-attr]
        "vacancy",
        "resume",
        "draft",
        "profile-extra",
    ]


def test_feed_review_rules_live_in_the_command() -> None:
    command = ChatCommand(
        id="feed-review",
        kind="feed_review",
        provider="moonshot",
        model="kimi",
        prompts={"triage": "builtin.feed-review.triage", "decide": "builtin.feed-review.decide"},
        review={
            "max_items": 20,
            "skip_reviewed": False,
            "no_tailor_platforms": ["hh", "telegram"],
            "confirm": {"delete": False},
        },
    )
    config = parse_chat_config({"commands": [command.model_dump()]})
    saved = config_data(config)["commands"][0]
    assert saved["review"]["max_items"] == 20
    assert saved["review"]["confirm"]["delete"] is False
    assert saved["review"]["confirm"]["hide"] is True


def test_feed_review_rules_are_only_for_feed_review() -> None:
    with pytest.raises(ChatConfigError, match="review — только у kind=feed_review"):
        parse_chat_config(
            {
                "commands": [
                    {"id": "t1", "kind": "tailor", "review": {"max_items": 10}},
                ]
            }
        )
    with pytest.raises(ChatConfigError, match="неизвестные платформы"):
        parse_chat_config(
            {
                "commands": [
                    {
                        "id": "feed-review",
                        "kind": "feed_review",
                        "provider": "p",
                        "model": "m",
                        "prompts": {"triage": "x", "decide": "y"},
                        "review": {"no_tailor_platforms": ["nope"]},
                    }
                ]
            }
        )


def test_prompts_section_moved() -> None:
    with pytest.raises(ChatConfigError, match=r"переехал в prompts\.yaml"):
        parse_chat_config(
            {
                "prompts": [{"id": "p1", "text": "x"}],
                "commands": [{"id": "c1", "kind": "prompt", "prompt": "p1"}],
            }
        )


def test_errors_are_all_reported() -> None:
    data = {
        "commands": [
            {"id": "clear", "kind": "prompt", "prompt": "builtin.cover-letter"},
            {"id": "b", "kind": "prompt"},
            {"id": "c", "kind": "tailor", "prompt": "builtin.cover-letter", "context": ["resume"]},
            {"id": "d", "kind": "prompt", "prompt": "builtin.cover-letter", "lang": "en"},
            {
                "id": "e",
                "kind": "prompt",
                "prompt": "builtin.cover-letter",
                "context": ["vacancy", "vacancy"],
            },
            {"id": "memory", "kind": "prompt", "prompt": "builtin.cover-letter"},
            {"id": "profile-extra", "kind": "prompt", "prompt": "builtin.cover-letter"},
            {
                "id": "f",
                "kind": "prompt",
                "prompt": "builtin.cover-letter",
                "context": ["vacancy", "resume", "draft", "profile-extra", "resume"],
            },
        ],
    }
    with pytest.raises(ChatConfigError) as exc:
        parse_chat_config(data)
    errors = "\n".join(exc.value.errors)
    assert "id зарезервирован" in errors
    assert "нужен prompt" in errors
    assert "не задаётся prompt" in errors
    assert "не задаётся context" in errors
    assert "только у kind=cover_letter" in errors
    assert "блоки не повторяются" in errors
    assert "не больше четырёх блоков" in errors


def test_missing_prompt_is_a_store_error(tmp_path: Path) -> None:
    path = tmp_path / "chat.yaml"
    path.write_text(
        "commands:\n  - id: c1\n    kind: prompt\n    prompt: missing\n", encoding="utf-8"
    )
    store = ChatConfigStore(path)
    assert store.load() == ChatConfig()
    assert any("нет промпта 'missing'" in e for e in store.errors)


def test_empty_limits() -> None:
    with pytest.raises(ChatConfigError, match="history_chars"):
        parse_chat_config({"limits": {"history_chars": 0}})


def test_missing_file_is_empty(tmp_path: Path) -> None:
    store = ChatConfigStore(tmp_path / "chat.yaml")
    assert store.load() == ChatConfig()
    assert store.errors == []
    assert store.version()


def test_store_keeps_last_valid_version(tmp_path: Path) -> None:
    path = tmp_path / "chat.yaml"
    path.write_text(GOOD, encoding="utf-8")
    store = ChatConfigStore(path)
    config = store.load()
    assert config.command("l1").lang == "en"  # type: ignore[union-attr]

    path.write_text("commands: [", encoding="utf-8")
    assert store.load() is config  # the broken file does not replace it
    assert store.errors


def test_save_keeps_comments_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "chat.yaml"
    path.write_text("# keep me\n" + GOOD, encoding="utf-8")
    store = ChatConfigStore(path)
    config = store.load()
    commands = [
        *config.commands,
        ChatCommand(id="c2", kind="prompt", prompt="builtin.cover-letter"),
    ]
    updated = config.model_copy(
        update={"commands": commands, "limits": ChatLimits(history_chars=5)}
    )
    store.save(config_data(updated))
    text = path.read_text(encoding="utf-8")
    assert "# keep me" in text
    reloaded = ChatConfigStore(path).load()
    assert reloaded.command("c2") is not None
    assert reloaded.limits.history_chars == 5
    assert "lang: en" in text


def test_repository_chat_yaml_is_readable() -> None:
    """Only that the shipped file parses: its content is the user's to change."""
    store = ChatConfigStore(Path(__file__).parents[1] / "config" / "chat.yaml")
    assert store.load().commands
    assert store.errors == []
