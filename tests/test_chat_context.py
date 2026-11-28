"""The chat's context (spec 045 §4.5, §5): parsing, blocks, history and the budget. Pure."""

from vacancy_aggregator.chat.commands import Parsed, help_text, parse_input
from vacancy_aggregator.chat.config import ChatCommand, ChatLimits
from vacancy_aggregator.chat.context import (
    MEMORY_CHARS,
    Block,
    Turn,
    VacancyData,
    assemble,
    fit_history,
    system_part,
    truncate,
)


def test_parse_input() -> None:
    assert parse_input("/cl-write сделай короче") == Parsed("cl-write", "сделай короче")
    assert parse_input("/cv-eval") == Parsed("cv-eval", "")
    assert parse_input("  /clear  ") == Parsed("clear", "")
    assert parse_input("текст /clear") is None
    assert parse_input("/Bad") is None
    assert parse_input("") is None


def test_truncate() -> None:
    assert truncate("abc", 10) == ("abc", False)
    text, cut = truncate("abcdef", 3)
    assert cut and text.startswith("abc") and "обрезано" in text


def test_system_part_order_and_empty_blocks() -> None:
    limits = ChatLimits()
    blocks = [
        Block("draft", "письмо"),
        Block("vacancy", VacancyData("Разработчик", company="Acme").text()),
        Block("resume", None),
    ]
    system, kinds = system_part("Инструкция", blocks, limits)
    assert kinds == ["vacancy", "resume", "draft"]
    assert system.index("## Вакансия") < system.index("## Резюме") < system.index("## Черновик")
    assert "Компания: Acme" in system
    assert "резюме не выбрано" in system
    assert "Инструкция команды" in system


def test_system_part_marks_truncation_and_dropped_history() -> None:
    limits = ChatLimits(vacancy_chars=10)
    system, _ = system_part(None, [Block("vacancy", "x" * 50)], limits, dropped=3)
    assert "обрезано" in system
    assert "Часть истории опущена (3 сообщений)" in system


def test_fit_history_drops_oldest_keeps_last() -> None:
    turns = [Turn("user", "a" * 10), Turn("assistant", "b" * 10), Turn("user", "c" * 10)]
    kept, dropped = fit_history(turns, 15)
    assert dropped == 2
    assert kept == [turns[-1]]
    # The last one is kept even if it alone is bigger than the budget.
    kept, dropped = fit_history([Turn("user", "x" * 100)], 5)
    assert dropped == 0 and len(kept) == 1


def test_assemble_uses_only_given_turns() -> None:
    turns = [Turn("user", "что улучшить?")]
    result = assemble(command="Оцени.", blocks=[], limits=ChatLimits(), turns=turns)
    assert result.messages == turns
    assert result.blocks == []
    assert result.history_sent == 1 and result.history_dropped == 0


def test_help_text_lists_commands() -> None:
    commands = [
        ChatCommand(id="cv-eval", name="Оценить", description="Кратко", kind="prompt", prompt="p")
    ]
    text = help_text(commands)
    assert "/cv-eval · Оценить — Кратко" in text
    assert "/clear" in text
    assert "/memory" in text and "/profile-extra" in text


def test_profile_extra_and_memory_go_in_order() -> None:
    """Spec 053 §3.4: vacancy → resume → extra profile → draft, memory last."""
    limits = ChatLimits()
    blocks = [
        Block("draft", "письмо"),
        Block("profile-extra", "Пет-проект: бот"),
        Block("vacancy", VacancyData("Разработчик").text()),
        Block("resume", "Резюме"),
    ]
    system, kinds = system_part("Инструкция", blocks, limits, memory="не предлагать геймдев")
    assert kinds == ["vacancy", "resume", "profile-extra", "draft"]
    order = [
        system.index("## Вакансия"),
        system.index("## Резюме"),
        system.index("## Дополнительные сведения профиля"),
        system.index("## Черновик"),
    ]
    assert order == sorted(order)
    assert system.index("## Черновик") < system.index("## Память пользователя")
    assert "не предлагать геймдев" in system and "приоритет у них" in system


def test_empty_documents_add_no_blocks() -> None:
    limits = ChatLimits()
    assembled = assemble(
        command=None,
        blocks=[],
        limits=limits,
        turns=[Turn("user", "x")],
    )
    assert "## Дополнительные сведения профиля" not in assembled.system
    assert assembled.profile_extra.included is False
    assert assembled.memory.included is False


def test_meta_counts_and_truncation() -> None:
    limits = ChatLimits()
    assembled = assemble(
        command=None,
        blocks=[Block("profile-extra", "p" * 10)],
        limits=limits,
        turns=[Turn("user", "x")],
        memory="m" * 10,
    )
    assert assembled.memory.as_dict() == {"included": True, "chars": 10, "truncated": False}
    assert assembled.profile_extra.as_dict() == {
        "included": True,
        "chars": 10,
        "truncated": False,
    }
    long = assemble(
        command=None,
        blocks=[],
        limits=limits,
        turns=[Turn("user", "x")],
        memory="m" * (MEMORY_CHARS + 1),
    )
    assert long.memory.truncated is True
    assert long.memory.chars == MEMORY_CHARS
    assert "обрезано" in long.system


def test_wishes_go_after_the_letter_rules() -> None:
    from vacancy_aggregator.llm.prompt import VacancyInput, user_prompt
    from vacancy_aggregator.tailor.material import user_prompt as tailor_prompt

    text = user_prompt(VacancyInput("Разработчик"), "Резюме", "ru", "сделай короче")
    assert text.index("## Язык письма") < text.index("## Пожелания пользователя")
    assert "сделай короче" in text
    tailored = tailor_prompt({}, {}, "ru", "акцент на архитектуре")
    assert "ПОЖЕЛАНИЯ ПОЛЬЗОВАТЕЛЯ" in tailored and "акцент на архитектуре" in tailored
