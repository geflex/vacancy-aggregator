"""Company keys and duplicate hints (spec 021 §2, §3.2), on real spellings (appendix A)."""

import pytest

from vacancy_aggregator.companies.names import (
    find_duplicates,
    has_legal_form,
    is_similar,
    key,
    strip_legal_form,
    translit_key,
)


@pytest.mark.parametrize(
    "names",
    [
        ["Водород", "ЗАО Водород", "ООО «Водород»", "зао  водород"],
        ["Novakid Inc", "Novakid"],
        ["ООО РА Дельта", "РА Дельта"],
        ["ООО АФЛТ-Системс", "АФЛТ-Системс"],
        ["ТОО Emerging Travel Group", "Emerging Travel Group"],
        ["ПАО Московская Биржа", "Московская Биржа"],
        ["ЧК TECH LAB LTD.", "ТОО ЧК TECH LAB LTD."],
        ["УП ИВЦ Минфина", "ИВЦ Минфина"],
        ["X5, Медиа", "X5 Медиа"],
        ["8westconsulting", "8 West Consulting"],
        ["NEWHR", "ООО New.HR"],
        [
            "Закрытое акционерное общество «Белорусско-Швейцарский Банк «БСБ Банк»",
            "ЗАО Белорусско-Швейцарский Банк БСБ Банк",
        ],
        ["Общество с ограниченной ответственностью Ёлка", "ООО Елка"],
    ],
)
def test_one_key(names: list[str]) -> None:
    assert len({key(n) for n in names}) == 1


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Ozon Tech", "Ozon Банк"),
        ("Сбер", "Сбер Банк"),
        ("Astra", "Abstra"),
        ("АО", "ООО"),  # nothing but a legal form: keyed by itself
        ("ГК Орбита", "Орбита"),  # «ГК» is not a legal form
    ],
)
def test_different_keys(a: str, b: str) -> None:
    assert key(a) != key(b)


def test_legal_form_inside_a_word_stays() -> None:
    assert key("Аолтех") == "аолтех"
    assert key("Incredible LLC") == "incredible"
    assert strip_legal_form("ЗАО «Водород»") == "водород"
    assert has_legal_form("ООО Финфрейм") and not has_legal_form("Финфрейм")


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("VADAROD", "Водород"),
        ("2GIS", "2ГИС"),
        ("SM Lab", "СМ Лаб"),
        ("MTS Web Services", "МТС Web Services"),
        ("AstraZeneca", "АстраЗенека"),
        ("COMTEK Inc.", "КОМТЕК"),
    ],
)
def test_translit_meets(a: str, b: str) -> None:
    assert translit_key(key(a)) == translit_key(key(b))


def test_similar() -> None:
    assert is_similar(key("BrainShells"), key("BrainShels"))
    assert not is_similar(key("Яндекс"), key("Ozon Tech"))
    assert not is_similar("abcd", "abce")  # too short


def test_find_duplicates() -> None:
    companies = {
        1: ["Водород", "ЗАО Водород"],
        2: ["VADAROD"],
        3: ["Сбер"],
        4: ["Сбер Банк", "ОАО Сбер Банк"],
        5: ["BrainShells"],
        6: ["BrainShels"],
        7: ["Яндекс"],
        8: ["Ozon"],
        9: ["Ozon Tech"],
        10: ["Ozon Банк"],
    }
    found = find_duplicates(companies, distinct={(8, 10)})
    assert found == {
        (1, 2): "translit",
        (3, 4): "prefix",
        (8, 9): "prefix",
        (5, 6): "similar",
    }
