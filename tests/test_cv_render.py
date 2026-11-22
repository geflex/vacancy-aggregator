"""Templates and renderers of resumes (spec 010 §2, §3, §5). A synthetic profile."""

import shutil
from io import BytesIO

import pytest
from pypdf import PdfReader
from test_cv import T, run

from vacancy_aggregator.cv.latex import LatexError, build, log_tail
from vacancy_aggregator.cv.pdf import page_count
from vacancy_aggregator.cv.render import (
    Template,
    TemplateError,
    builtin_templates,
    check,
    render,
    tex_escape,
)

LATEX = builtin_templates()["builtin:latex"]
HTML = builtin_templates()["builtin:html"]
SPECIAL = "50% & $_# {x} ~^ \\"


def own(body: str, engine: str = "html") -> Template:
    return Template(id="1", name="Мой", engine=engine, body=body)  # type: ignore[arg-type]


def test_tex_escape() -> None:
    assert tex_escape(SPECIAL) == (
        r"50\% \& \$\_\# \{x\} \textasciitilde{}\textasciicircum{} \textbackslash{}"
    )


def test_latex_source() -> None:
    res = run(
        {
            "companies": {
                "old": {"page_break": True},
                "acme": {"achievements": {"mid": {"text": T(SPECIAL)}}},
            },
            "layout": {"section_breaks": {"skills": True}, "justify": False},
        }
    )
    source = render(res.cv, LATEX)
    assert r"\begin{document}" in source and r"{\huge Иван Петров}" in source
    assert r"\item {\raggedright 50\% \& \$\_\#" in source  # escaped, aligned left
    assert r"\href{https://t.me/ivan}{@ivan}" in source
    assert r"\cvicon{1.0em}{-0.15em}{16}{16}{fill}{M16 8C16" in source  # editor_py's tg.svg
    assert source.splitlines().count(r"\newpage") == 2  # before OldCo and before «Навыки»
    assert r"\textbf{СУБД:} PostgreSQL, Redis" in source and "<<" not in source
    # Every company is an unbreakable box; loose lines over the ratio go flush left.
    assert source.count(r"\begin{minipage}[t]{\linewidth}") == 2
    assert r"\newcommand{\cvraggedratio}{2}" in source and "microtype" in source


def test_html_source() -> None:
    res = run({"companies": {"old": {"page_break": True}}, "layout": {"justify": False}})
    html = render(res.cv, HTML)
    assert "Иван Петров" in html and "ACME" in html and "<b>СУБД:</b> PostgreSQL, Redis" in html
    assert 'class="company break"' in html and "text-align: left" in html
    assert ".company { break-inside: avoid; }" in html
    assert "<svg" in html and "{{" not in html


def test_own_template_groups_by_project() -> None:
    body = (
        "{% for c in cv.companies %}{% for g in c.groups %}"
        "[{{ g.project.text }}: {% for a in g.achievements %}{{ a.id }} {% endfor %}]"
        "{% endfor %}({% for a in c.ungrouped %}{{ a.id }} {% endfor %}){% endfor %}"
    )
    assert render(run({}).cv, own(body)) == "[Платформа: ui ](mid cache )(tests )"
    # The built-in templates do not group: projects first, then every achievement.
    assert "Ускорил таблицу" in render(run({}).cv, HTML)


def test_achievements_label_only_with_projects() -> None:
    """«Достижения:» is printed only when the company shows projects (spec 010 §5, criterion 18)."""
    hidden = run({"companies": {"acme": {"show_projects": False}}})
    for engine in ("latex", "html", "markdown", "text"):
        template = builtin_templates()[f"builtin:{engine}"]
        assert "Достижения" in render(run({}).cv, template)
        assert "Достижения" not in render(hidden.cv, template)


def test_template_errors_and_sandbox() -> None:
    with pytest.raises(TemplateError, match="строка 2"):
        check("html", "ok\n{% for %}")
    with pytest.raises(TemplateError, match="строка 2"):
        render(run({}).cv, own("ok\n{{ cv.nothing.deeper }}"))
    # No way out of the context: no attributes of Python internals.
    with pytest.raises(TemplateError):
        render(run({}).cv, own("{{ cv.__class__.__mro__[1].__subclasses__() }}"))
    with pytest.raises(TemplateError):
        render(run({}).cv, own("{{ ''.__class__.__mro__[1].__subclasses__() }}"))
    # LaTeX syntax: << >> and <% %>; `raw` skips escaping.
    tex = own(
        "<% for c in cv.companies %><< c.name >>_<% endfor %><< '&' | raw >><< '&' >>", "latex"
    )
    assert render(run({}).cv, tex) == "Acme_OldCo_&\\&"


def test_log_tail() -> None:
    log = "a\nb\n! Undefined control sequence.\nl.5 \\foo\nc"
    assert log_tail(log) == "! Undefined control sequence.\nl.5 \\foo\nc"


needs_lualatex = pytest.mark.skipif(shutil.which("lualatex") is None, reason="no lualatex")


@needs_lualatex
async def test_latex_build() -> None:
    res = run(
        {
            "companies": {
                "old": {"page_break": True},
                "acme": {"achievements": {"mid": {"text": T(SPECIAL)}}},
            }
        }
    )
    pdf = await build(render(res.cv, LATEX))
    assert pdf.startswith(b"%PDF") and page_count(pdf) == 2
    grouped = run({"layout": {"group_by_project": True}})  # spec 010 §5
    assert (await build(render(grouped.cv, LATEX))).startswith(b"%PDF")


@needs_lualatex
async def test_running_title_on_a_page_with_a_section() -> None:
    """A page that begins with a section title has no running head above it (spec 010 §2)."""
    res = run({"layout": {"section_breaks": {"education": True}}})
    pdf = await build(render(res.cv, LATEX))
    pages = [page.extract_text() or "" for page in PdfReader(BytesIO(pdf)).pages]
    education = next(text for text in pages if "Университет" in text)
    assert "ОПЫТ" not in education  # no running head of the previous section either
    # The heading itself is there, once (small caps come out with a space: «ОБР АЗОВАНИЕ»).
    assert education.replace(" ", "").count("ОБРАЗОВАНИЕ") == 1


@needs_lualatex
async def test_latex_error() -> None:
    with pytest.raises(LatexError) as info:
        await build("\\documentclass{article}\\begin{document}\\nosuchmacro\\end{document}")
    assert "Undefined control sequence" in info.value.log
