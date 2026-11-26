"""Spec 037 §4.2–§4.3: the tool schema describes its fields, the prompt lists kinds and fields."""

from vacancy_aggregator.prompts import STEP_BUILTINS, builtin_text
from vacancy_aggregator.tailor.schema import KINDS, RawSuggestion


def test_raw_suggestion_fields_are_described() -> None:
    schema = RawSuggestion.model_json_schema()
    properties = schema["properties"]
    for name in RawSuggestion.model_fields:
        assert properties[name].get("description"), name
    assert "id компании" in properties["company_id"]["description"]


def test_builtin_prompt_lists_every_kind_with_its_fields() -> None:
    text = builtin_text(STEP_BUILTINS["tailor.suggest"])
    for kind in KINDS:
        assert f"`{kind}`" in text
    line = next(line for line in text.splitlines() if "`achievement_text`" in line)
    assert "`company_id`" in line
    assert "`achievement_id`" in line
    assert "`text`" in line
