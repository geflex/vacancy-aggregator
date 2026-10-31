"""The resume as Markdown (spec 010 §4.1). A synthetic profile, as in `test_cv`."""

from test_cv import T, run

from vacancy_aggregator.cv.markdown import md_escape, render_markdown


def test_md_escape() -> None:
    assert md_escape("2*3 = 6_x [a](b) <i>") == r"2\*3 = 6\_x \[a\](b) \<i\>"
    assert md_escape("# не заголовок\n- не список\n1. не пункт\nC# и e-commerce") == (
        "\\# не заголовок\n\\- не список\n\\1. не пункт\nC# и e-commerce"
    )
    assert md_escape("a\\b `code`") == r"a\\b \`code\`"


def test_markdown() -> None:
    res = run(
        {
            "companies": {
                "old": {"page_break": True},
                "acme": {"achievements": {"mid": {"text": T("# Ускорил *всё* на 50%_")}}},
            },
            "layout": {"section_breaks": {"skills": True}},
        }
    )
    md = render_markdown(res.cv)
    lines = md.splitlines()
    assert lines[0] == "# Иван Петров"
    assert "[@ivan](https://t.me/ivan)" in md
    assert "## ОПЫТ" in lines and "## НАВЫКИ" in lines  # the variant's labels
    assert any(line.startswith("### Acme — ") for line in lines)
    assert r"- \# Ускорил \*всё\* на 50%\_" in lines  # literal, not a heading or emphasis
    assert "- **СУБД:** PostgreSQL, Redis" in lines
    assert "**Стек:**" in md
    # No page breaks, icons or engine markup.
    assert "\\newpage" not in md and "<svg" not in md and "break" not in md
    assert md.endswith("\n") and "\n\n\n" not in md


def test_markdown_minimal() -> None:
    res = run({})
    md = render_markdown(res.cv)
    assert md.startswith("# Иван Петров\n")
