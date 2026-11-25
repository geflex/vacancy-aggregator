"""`chat.yaml` (spec 045 §4.1): parsing, checks and the store."""

from pathlib import Path

import pytest

from vacancy_aggregator.chat.config import (
    ChatCommand,
    ChatConfig,
    ChatConfigError,
    ChatLimits,
    ChatPrompt,
    config_data,
    parse_chat_config,
)
from vacancy_aggregator.chat.store import ChatConfigStore

GOOD = """
prompts:
  - id: p1
    name: Промпт
    text: "Оцени это."
commands:
  - id: c1
    name: Команда
    kind: prompt
    prompt: p1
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
        {
            "prompts": [{"id": "p1", "text": "x"}],
            "commands": [{"id": "c1", "kind": "prompt", "prompt": "p1"}],
        }
    )
    assert config.command("c1") is not None
    assert config.limits == ChatLimits()
    assert config.prompt("p1") is not None


def test_errors_are_all_reported() -> None:
    data = {
        "prompts": [{"id": "p1", "text": "x"}, {"id": "p1", "text": "y"}],
        "commands": [
            {"id": "clear", "kind": "prompt", "prompt": "p1"},
            {"id": "a", "kind": "prompt", "prompt": "missing"},
            {"id": "b", "kind": "prompt"},
            {"id": "c", "kind": "tailor", "prompt": "p1", "context": ["resume"]},
            {"id": "d", "kind": "prompt", "prompt": "p1", "lang": "en"},
            {"id": "e", "kind": "prompt", "prompt": "p1", "context": ["vacancy", "vacancy"]},
        ],
    }
    with pytest.raises(ChatConfigError) as exc:
        parse_chat_config(data)
    errors = "\n".join(exc.value.errors)
    assert "повторяется id 'p1'" in errors
    assert "id зарезервирован" in errors
    assert "нет промпта 'missing'" in errors
    assert "нужен prompt" in errors
    assert "не задаётся prompt" in errors
    assert "не задаётся context" in errors
    assert "только у kind=cover_letter" in errors
    assert "блоки не повторяются" in errors


def test_empty_prompt_and_limits() -> None:
    with pytest.raises(ChatConfigError, match="текст промпта пустой"):
        parse_chat_config({"prompts": [{"id": "p", "text": "  "}]})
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
    assert config.prompt("p1") is not None
    assert config.command("l1").lang == "en"  # type: ignore[union-attr]

    path.write_text("commands: [", encoding="utf-8")
    assert store.load() is config  # the broken file does not replace it
    assert store.errors


def test_save_keeps_comments_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "chat.yaml"
    path.write_text("# keep me\n" + GOOD, encoding="utf-8")
    store = ChatConfigStore(path)
    config = store.load()
    prompts = [*config.prompts, ChatPrompt(id="p2", name="Новый", text="Другой")]
    commands = [*config.commands, ChatCommand(id="c2", kind="prompt", prompt="p2")]
    updated = config.model_copy(
        update={"prompts": prompts, "commands": commands, "limits": ChatLimits(history_chars=5)}
    )
    store.save(config_data(updated))
    text = path.read_text(encoding="utf-8")
    assert "# keep me" in text
    reloaded = ChatConfigStore(path).load()
    assert reloaded.prompt("p2") is not None
    assert reloaded.command("c2") is not None
    assert reloaded.limits.history_chars == 5
    assert "lang: en" in text


def test_repository_chat_yaml_is_readable() -> None:
    """Only that the shipped file parses: its content is the user's to change."""
    store = ChatConfigStore(Path(__file__).parents[1] / "config" / "chat.yaml")
    assert store.load().commands
    assert store.errors == []
