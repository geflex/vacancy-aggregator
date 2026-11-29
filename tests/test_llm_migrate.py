"""`va llm migrate`: old presets and chat.yaml into the single llm.yaml (spec 055 §10)."""

from pathlib import Path

import pytest

from vacancy_aggregator.llm.config import parse_config
from vacancy_aggregator.llm.migrate import MigrationError, apply, convert

OLD_LLM = {
    "providers": [
        {"id": "anthropic", "protocol": "anthropic"},
        {"id": "moonshot", "protocol": "openai", "base_url": "https://api.moonshot.ai/v1"},
    ],
    "presets": [
        {"id": "sonnet", "provider": "anthropic", "model": "claude-sonnet-5-5"},
        {"id": "kimi", "provider": "moonshot", "model": "kimi-k3.1-pro"},
    ],
    "default_preset": "sonnet",
    "analyst_presets": [
        {"id": "analyst-haiku", "provider": "anthropic", "model": "claude-haiku-5-5"},
        {"id": "analyst-kimi", "provider": "moonshot", "model": "kimi-k3.1-pro"},
    ],
    "default_analyst_preset": "analyst-haiku",
    "tailor_presets": [
        {
            "id": "tailor",
            "provider": "anthropic",
            "model": "claude-haiku-5-5",
            "prompts": {"suggest": "builtin.tailor.suggest"},
        }
    ],
    "default_tailor_preset": "tailor",
    "interview_presets": [
        {"id": "interview-haiku", "provider": "anthropic", "model": "claude-haiku-5-5"}
    ],
    "default_interview_preset": "interview-haiku",
}
OLD_CHAT = {
    "commands": [
        {"id": "cv-eval", "kind": "prompt", "prompt": "cv-eval", "context": ["vacancy"]},
        {
            "id": "cl-write",
            "kind": "cover_letter",
            "preset": "kimi",
            "lang": "auto",
        },
        {"id": "cv-tailor", "kind": "tailor"},
        {"id": "interview-prepare", "kind": "interview"},
        {
            "id": "feed-review",
            "kind": "feed_review",
            "provider": "moonshot",
            "model": "kimi-k3.1-pro",
            "prompts": {
                "triage": "builtin.feed-review.triage",
                "decide": "builtin.feed-review.decide",
            },
            "review": {"max_items": 20},
        },
    ],
    "limits": {"history_chars": 1000},
}


def test_convert_presets_commands_and_defaults() -> None:
    result = convert(OLD_LLM, OLD_CHAT)
    config = parse_config(result.data)
    assert result.warnings == []
    assert config.default_command("cover_letter").id == "cl-write"
    assert config.default_command("tailor").id == "cv-tailor"
    assert config.default_command("interview").id == "interview-prepare"
    assert config.default_command("analyst").id == "analyst-haiku"
    assert config.command("cl-write").model == "kimi-k3.1-pro"
    assert config.command("cl-write").prompt is None  # the built-in letter
    assert config.command("cv-tailor").steps["suggest"].prompt == "builtin.tailor.suggest"
    assert config.command("feed-review").steps["triage"].prompt == "builtin.feed-review.triage"
    assert config.command("feed-review").review is not None
    assert config.limits.history_chars == 1000
    assert config.defaults.chat is not None and config.defaults.chat.model == "claude-sonnet-5-5"
    # Presets that were not the default become hidden feature commands.
    assert not config.command("analyst-kimi").chat_visible
    assert any(m.id == "kimi-k3.1-pro" for m in config.provider("moonshot").models)


def test_convert_needs_a_preset_for_a_feature_command() -> None:
    broken = {**OLD_LLM, "tailor_presets": [], "default_tailor_preset": None}
    with pytest.raises(MigrationError, match="нет пресета"):
        convert(broken, OLD_CHAT)


def test_apply_writes_backups_and_removes_chat(tmp_path: Path) -> None:
    import yaml

    llm = tmp_path / "llm.yaml"
    chat = tmp_path / "chat.yaml"
    llm.write_text(yaml.safe_dump(OLD_LLM, allow_unicode=True), encoding="utf-8")
    chat.write_text(yaml.safe_dump(OLD_CHAT, allow_unicode=True), encoding="utf-8")
    result, backups = apply(llm, chat)
    assert len(backups) == 2
    assert not chat.exists()
    assert (tmp_path / "llm.yaml.bak").exists()
    assert (tmp_path / "chat.yaml.bak").exists()
    config = parse_config(yaml.safe_load(llm.read_text(encoding="utf-8")))
    assert config.command("cv-eval") is not None
    assert result.data["commands"]


def test_dry_run_changes_nothing(tmp_path: Path) -> None:
    import yaml

    llm = tmp_path / "llm.yaml"
    chat = tmp_path / "chat.yaml"
    text = yaml.safe_dump(OLD_LLM, allow_unicode=True)
    llm.write_text(text, encoding="utf-8")
    chat.write_text(yaml.safe_dump(OLD_CHAT, allow_unicode=True), encoding="utf-8")
    apply(llm, chat, dry_run=True)
    assert llm.read_text(encoding="utf-8") == text
    assert chat.exists()
