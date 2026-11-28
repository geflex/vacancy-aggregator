"""The prompt library (spec 050 §3): parsing, built-ins, references and the store."""

from pathlib import Path

import pytest

from vacancy_aggregator.prompts import (
    BUILTINS,
    STEP_BUILTINS,
    STEP_MENTIONS,
    Library,
    Prompt,
    PromptConfigError,
    PromptMissing,
    PromptStore,
    Use,
    all_builtins,
    config_data,
    parse_prompts,
)


def test_parse_good() -> None:
    config = parse_prompts(
        {
            "prompts": [
                {"id": "a", "name": "A", "text": "Вакансия: текст", "requires": ["Вакансия"]},
                {"id": "b", "text": "другой"},
            ]
        }
    )
    assert [p.id for p in config.prompts] == ["a", "b"]
    assert config.prompt("a").requires == ["Вакансия"]  # type: ignore[union-attr]
    assert config_data(config)["prompts"][0]["name"] == "A"


def test_parse_errors() -> None:
    cases = (
        {"prompts": [{"id": "a", "text": "x"}, {"id": "a", "text": "y"}]},
        {"prompts": [{"id": "builtin.x", "text": "x"}]},
        {"prompts": [{"id": "Bad Id", "text": "x"}]},
        {"prompts": [{"id": "a", "text": "  "}]},
        {"prompts": [{"id": "a", "text": "x", "requires": [""]}]},
        {"prompts": [{"id": "a", "text": "x", "requires": ["y", "y"]}]},
        {"prompts": [{"id": "a", "text": "x", "requires": ["Вакансия"]}]},
        {"prompts": [], "unknown": True},
    )
    for data in cases:
        with pytest.raises(PromptConfigError):
            parse_prompts(data)
    with pytest.raises(PromptConfigError, match="Вакансия"):
        parse_prompts({"prompts": [{"id": "a", "text": "x", "requires": ["Вакансия"]}]})


def test_builtins_are_complete() -> None:
    ids = {p.id for p in all_builtins()}
    assert ids == set(BUILTINS)
    assert set(STEP_BUILTINS) == {
        "analyst.generate_sql",
        "analyst.answer",
        "interview.ask",
        "interview.grade",
        "interview.dont_know",
        "tailor.suggest",
        "metadata.fill",
        "feed_review.triage",
        "feed_review.decide",
    }
    library = Library()
    for step, builtin_id in STEP_BUILTINS.items():
        assert library.check_use(Use(builtin_id, step, step)) == []


def test_step_requirement_is_checked() -> None:
    library = Library((Prompt(id="p", text="просто текст"),))
    assert library.check_use(Use("p", "tailor.suggest", "шаг")) == [
        "шаг: промпт 'p' должен упоминать хотя бы одно из: TailorReply"
    ]
    assert library.check_use(Use("p", "interview.grade", "шаг")) == []


def test_text_and_missing() -> None:
    library = Library((Prompt(id="p", text="свой"),))
    assert library.text(None, "builtin.cover-letter").startswith("Твоя задача")
    assert library.text("builtin.cover-letter", "builtin.chat").startswith("Твоя задача")
    assert library.text("p", "builtin.chat") == "свой"
    with pytest.raises(PromptMissing):
        library.text("gone", "builtin.chat")
    assert library.resolve_step({"suggest": "p"}, "tailor.suggest") == "свой"
    assert library.resolve_step({}, "tailor.suggest") == library.text(
        "builtin.tailor.suggest", "builtin.chat"
    )


def test_requirements_are_literal() -> None:
    library = Library((Prompt(id="p", text="Про {вакансия}", requires=["{ВАКАНСИЯ}"]),))
    assert library.check_use(Use("p", label="пресет")) == []


def test_store_keeps_comments_and_last_valid(tmp_path: Path) -> None:
    path = tmp_path / "prompts.yaml"
    path.write_text(
        "# head\nprompts:\n  - id: a  # mine\n    text: x\n",
        encoding="utf-8",
    )
    store = PromptStore(path)
    assert store.load().prompt("a") is not None
    store.save({"prompts": [{"id": "a", "text": "x"}, {"id": "b", "text": "y"}]})
    text = path.read_text(encoding="utf-8")
    assert "# head" in text and "# mine" in text
    assert PromptStore(path).load().prompt("b") is not None

    path.write_text("prompts: [", encoding="utf-8")
    assert store.load().prompt("b") is not None  # the last valid config stays
    assert store.errors


def test_missing_file_is_empty(tmp_path: Path) -> None:
    store = PromptStore(tmp_path / "prompts.yaml")
    assert store.load().prompts == []
    assert store.errors == []


def test_repository_prompts_yaml_is_readable() -> None:
    store = PromptStore(Path(__file__).parents[1] / "config" / "prompts.yaml")
    assert store.load().prompts
    assert store.errors == []


def test_step_mentions_declared() -> None:
    assert set(STEP_MENTIONS) <= set(STEP_BUILTINS)
