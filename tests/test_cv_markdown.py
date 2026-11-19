"""Markdown and TXT outputs, grouping by project in the built-in templates (spec 010 §4.1, §5).
A synthetic profile, as in `test_cv`: Acme has project p1 with one achievement of it."""

import pytest
from test_cv import T, run

from vacancy_aggregator.cv.render import Template, builtin_templates, md_escape, render

MD = builtin_templates()["builtin:markdown"]
TXT = builtin_templates()["builtin:text"]
SPECIAL = "# Ускорил *всё* на 50%_"


def test_md_escape() -> None:
    assert md_escape("2*3 = 6_x [a](b) <i>") == r"2\*3 = 6\_x \[a\](b) \<i\>"
    assert md_escape("# не заголовок\n- не список\n1. не пункт\nC# и e-commerce") == (
        "\\# не заголовок\n\\- не список\n\\1. не пункт\nC# и e-commerce"
    )
    assert md_escape("a\\b `code`") == r"a\\b \`code\`"


def _cv(**layout: object):
    overrides: dict = {"companies": {"acme": {"achievements": {"mid": {"text": T(SPECIAL)}}}}}
    if layout:
        overrides["layout"] = layout
    return run(overrides).cv


def test_markdown() -> None:
    md = render(_cv(section_breaks={"skills": True}), MD)
    lines = md.splitlines()
    assert lines[0] == "# Иван Петров"
    assert "Москва · [@ivan](https://t.me/ivan)" in lines
    assert "## ОПЫТ" in lines and "## НАВЫКИ" in lines  # the variant's labels
    assert "### Acme — Senior Python-разработчик" in lines
    assert r"- \# Ускорил \*всё\* на 50%\_" in lines  # literal, not a heading or emphasis
    assert "- **СУБД:** PostgreSQL, Redis" in lines and "**Стек:**" in md
    assert "newpage" not in md and "<svg" not in md and "break" not in md
    assert md.endswith("\n") and "\n\n\n" not in md and " \n" not in md


def test_text() -> None:
    txt = render(_cv(), TXT)
    lines = txt.splitlines()
    assert lines[:3] == ["Иван Петров", "Senior-разработчик", "Москва · @ivan (https://t.me/ivan)"]
    assert f"- {SPECIAL}" in lines  # as is: no escaping, no markup
    assert "\\" not in txt and "**" not in txt and "#" not in txt.replace(SPECIAL, "")
    assert "Acme — Senior Python-разработчик" in lines and "СУБД: PostgreSQL, Redis" in lines
    assert txt.endswith("\n") and "\n\n\n" not in txt


def _between(text: str, start: str, end: str) -> str:
    """Case-insensitive: PDF templates put company names in capitals."""
    text, start, end = text.lower(), start.lower(), end.lower()
    return text[text.index(start) : text.index(end, text.index(start))]


@pytest.mark.parametrize("engine", ["markdown", "text", "html", "latex"])
def test_group_by_project(engine: str) -> None:
    template = builtin_templates()[f"builtin:{engine}"]
    flat = render(_cv(), template)
    grouped = render(_cv(group_by_project=True), template)
    acme = _between(grouped, "Платформа", "OldCo")
    # «Проект: Платформа», its achievement under it, then the ones without a project.
    assert acme.index("ускорил таблицу") < acme.index("достижения") < acme.index("внедрил кэш")
    acme_flat = _between(flat, "Acme", "OldCo")
    assert acme_flat.index("достижения") < acme_flat.index("ускорил таблицу")
    # Projects not shown: nothing to group, the output is flat.
    off = run(
        {"companies": {"acme": {"show_projects": False}}, "layout": {"group_by_project": True}}
    ).cv
    assert off.layout.group_by_project is False
    assert "Платформа" not in render(off, template)


def test_own_text_template() -> None:
    own = Template(id="1", name="Мой", engine="text", body="{{ cv.name }} {{ '*x*' }}")
    assert render(_cv(), own) == "Иван Петров *x*\n"
    md = Template(id="2", name="Мой", engine="markdown", body="{{ '*x*' }} {{ '*y*' | raw }}")
    assert render(_cv(), md) == "\\*x\\* *y*\n"
