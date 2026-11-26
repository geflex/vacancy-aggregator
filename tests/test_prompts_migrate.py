"""`va prompts migrate` (spec 050 §8.2): moving inline prompts without losing comments."""

from pathlib import Path

import pytest

from vacancy_aggregator.prompts.migrate import MigrationError, apply, summary

LLM = """# llm head
providers:
  - id: anthropic
    protocol: anthropic
presets:
  - id: letter  # my preset
    provider: anthropic
    model: m
    system_prompt: |
      Мой промпт письма.
tailor_presets:
  - id: t
    provider: anthropic
    model: m
    prompts:
      suggest: Мой промпт адаптации.
"""

CHAT = """# chat head
prompts:
  - id: cv-eval
    name: Оценка
    text: |
      Оцени.
commands:
  - id: cv-eval
    kind: prompt
    prompt: cv-eval
"""


def _files(tmp_path: Path) -> tuple[Path, Path, Path]:
    llm = tmp_path / "llm.yaml"
    chat = tmp_path / "chat.yaml"
    prompts = tmp_path / "prompts.yaml"
    llm.write_text(LLM, encoding="utf-8")
    chat.write_text(CHAT, encoding="utf-8")
    return llm, chat, prompts


def test_dry_run_changes_nothing(tmp_path: Path) -> None:
    llm, chat, prompts = _files(tmp_path)
    before = (llm.read_text(), chat.read_text())
    result = apply(llm, chat, prompts, dry_run=True)
    assert result.changed_llm and result.changed_chat and result.changed_prompts
    assert {p.id for p in result.added} == {"preset.letter", "t.suggest", "cv-eval"}
    assert not prompts.exists()
    assert (llm.read_text(), chat.read_text()) == before


def test_apply_moves_prompts_and_keeps_comments(tmp_path: Path) -> None:
    llm, chat, prompts = _files(tmp_path)
    result = apply(llm, chat, prompts)
    assert result.backups
    llm_text = llm.read_text(encoding="utf-8")
    chat_text = chat.read_text(encoding="utf-8")
    prompts_text = prompts.read_text(encoding="utf-8")
    assert "# llm head" in llm_text and "# my preset" in llm_text
    assert "system_prompt" not in llm_text
    assert "prompt: preset.letter" in llm_text
    assert "suggest: t.suggest" in llm_text
    assert "# chat head" in chat_text and "prompts:" not in chat_text
    assert "cv-eval" in prompts_text and "Мой промпт" in prompts_text

    # The second run has nothing to move.
    again = apply(llm, chat, prompts)
    assert again.empty
    assert summary(again) == "менять нечего"


def test_conflict_is_an_error_and_nothing_is_written(tmp_path: Path) -> None:
    llm, chat, prompts = _files(tmp_path)
    prompts.write_text(
        "prompts:\n  - id: preset.letter\n    text: другой текст\n", encoding="utf-8"
    )
    before = (llm.read_text(), chat.read_text(), prompts.read_text())
    with pytest.raises(MigrationError, match=r"preset\.letter"):
        apply(llm, chat, prompts)
    assert (llm.read_text(), chat.read_text(), prompts.read_text()) == before


def test_existing_same_text_is_reused(tmp_path: Path) -> None:
    llm, chat, prompts = _files(tmp_path)
    prompts.write_text("prompts:\n  - id: cv-eval\n    text: Оцени.\n", encoding="utf-8")
    result = apply(llm, chat, prompts)
    assert {p.id for p in result.added} == {"preset.letter", "t.suggest"}
    assert prompts.read_text(encoding="utf-8").count("id: cv-eval") == 1
