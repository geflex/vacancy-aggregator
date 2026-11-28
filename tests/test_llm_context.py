"""Memory and the extra profile (spec 053 §5): the pure rules of the document."""

import pytest

from vacancy_aggregator.domain import llm_context as lc


def test_clean_trims_and_cuts_with_a_note() -> None:
    assert lc.clean("  текст  ", 100) == ("текст", False)
    assert lc.clean("   ", 10) == (None, False)
    text, cut = lc.clean("x" * 20, 10)
    assert cut and text.startswith("x" * 10) and "обрезано" in text


def test_usage_parse_and_unknown_keys() -> None:
    assert lc.Usage.parse({}).as_dict() == lc.DEFAULT_USAGE
    parsed = lc.Usage.parse({"chats": False, "tailor": False})
    assert parsed.as_dict() == {
        "chats": False,
        "cover_letter": True,
        "tailor": False,
        "interview": True,
    }
    with pytest.raises(lc.LlmContextInvalid):
        lc.Usage.parse({"chats": "да"})
    with pytest.raises(lc.LlmContextInvalid):
        lc.Usage.parse({"nope": True})


def test_effective_texts_follow_the_switch_and_the_boxes() -> None:
    ctx = lc.LlmContext(" инструкции ", True, "факты", lc.Usage(chats=False), 3)
    assert ctx.memory_text() == "инструкции"
    assert ctx.effective_memory() == "инструкции"
    assert ctx.profile_extra_text("chats") is None
    assert ctx.profile_extra_text("tailor") == "факты"
    assert lc.LlmContext("инструкции", False, "факты", lc.Usage(), 3).effective_memory() is None
    assert lc.LlmContext("", True, "", lc.Usage(), 3).effective_profile_extra("chats") is None


def test_effective_texts_are_cut_to_the_budgets() -> None:
    ctx = lc.LlmContext(
        "m" * (lc.MEMORY_CHARS + 10), True, "p" * (lc.PROFILE_EXTRA_CHARS + 10), lc.Usage(), 1
    )
    memory = ctx.effective_memory() or ""
    extra = ctx.effective_profile_extra("chats") or ""
    assert memory.startswith("m" * lc.MEMORY_CHARS) and "обрезано" in memory
    assert extra.startswith("p" * lc.PROFILE_EXTRA_CHARS) and "обрезано" in extra
