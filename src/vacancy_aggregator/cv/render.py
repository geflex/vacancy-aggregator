"""A resolved resume through a template: LaTeX or HTML source of the PDF, or Markdown / plain
text (spec 009 §6, spec 010 §2, §3, §4.1).

Templates are Jinja in a sandbox: they see the resolved resume and the icons, nothing else.
The built-in ones ship with the package; own ones live in the database.
"""

import re
from functools import lru_cache
from importlib.resources import files
from typing import Any, Literal

from jinja2 import StrictUndefined, TemplateSyntaxError
from jinja2 import TemplateError as JinjaError
from jinja2.sandbox import SandboxedEnvironment
from markupsafe import Markup
from pydantic import BaseModel

from vacancy_aggregator.cv.icons import ICONS, Icon
from vacancy_aggregator.cv.resolve import ResolvedCv

type Engine = Literal["latex", "html", "markdown", "text"]
# What a variant renders: a PDF (through LaTeX or HTML) or a text (spec 010 §4.1).
type Output = Literal["pdf", "markdown", "text"]

ENGINES: tuple[Engine, ...] = ("latex", "html", "markdown", "text")
SOURCE_TYPES: dict[Engine, tuple[str, str]] = {
    "latex": (".tex", "application/x-tex"),
    "html": (".html", "text/html"),
    "markdown": (".md", "text/markdown"),
    "text": (".txt", "text/plain"),
}
OUTPUT_ENGINES: dict[Output, tuple[Engine, ...]] = {
    "pdf": ("latex", "html"),
    "markdown": ("markdown",),
    "text": ("text",),
}
# The variant's layout field with the chosen template, and its default.
LAYOUT_FIELDS: dict[Output, str] = {
    "pdf": "template",
    "markdown": "markdown_template",
    "text": "text_template",
}
DEFAULT_TEMPLATES: dict[Output, str] = {
    "pdf": "builtin:latex",
    "markdown": "builtin:markdown",
    "text": "builtin:text",
}


def output_of(engine: Engine) -> Output:
    return next(o for o, engines in OUTPUT_ENGINES.items() if engine in engines)


class Template(BaseModel):
    id: str
    name: str
    engine: Engine
    body: str
    builtin: bool = False


def _builtin(engine: Engine, name: str, file: str) -> Template:
    body = files("vacancy_aggregator.cv").joinpath("templates", file).read_text("utf-8")
    return Template(id=f"builtin:{engine}", name=name, engine=engine, body=body, builtin=True)


@lru_cache
def builtin_templates() -> dict[str, Template]:
    out = [
        _builtin("latex", "Стандартный (LaTeX)", "cv.tex"),
        _builtin("html", "Стандартный (HTML)", "cv.html"),
        _builtin("markdown", "Стандартный (Markdown)", "cv.md"),
        _builtin("text", "Стандартный (TXT)", "cv.txt"),
    ]
    return {t.id: t for t in out}


class TemplateError(Exception):
    """A template that does not compile or render; `line` — in the template, if known."""

    def __init__(self, message: str, line: int | None = None) -> None:
        self.line = line
        super().__init__(message)


# --- icons ---------------------------------------------------------------------------------------


def _svg(icon: Icon) -> Markup:
    paint = (
        f'fill="none" stroke="currentColor" stroke-width="{icon.stroke}" '
        'stroke-linecap="round" stroke-linejoin="round"'
        if icon.stroke
        else 'fill="currentColor" fill-rule="evenodd"'
    )
    style = f"height: {icon.height_em}em; width: auto; vertical-align: {icon.raise_em}em"
    return Markup(
        f'<svg viewBox="0 0 {icon.width} {icon.height}" style="{style}" {paint} '
        f'aria-hidden="true"><path d="{icon.path}"/></svg>'
    )


def _tikz(icon: Icon) -> Markup:
    """`\\cvicon{height}{raise}{box width}{box height}{paint}{path}`, defined by the template."""
    paint = f"draw, line width={icon.stroke}pt" if icon.stroke else "fill"
    return Markup(
        f"\\cvicon{{{icon.height_em}em}}{{{icon.raise_em}em}}{{{icon.width}}}{{{icon.height}}}"
        f"{{{paint}}}{{{icon.path}}}"
    )


# --- LaTeX escaping ------------------------------------------------------------------------------

_TEX = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_TEX_SPECIAL = re.compile("|".join(re.escape(c) for c in _TEX))


def tex_escape(value: Any) -> Markup:
    if isinstance(value, Markup):
        return value
    return Markup(_TEX_SPECIAL.sub(lambda m: _TEX[m.group()], str(value)))


def tex_url(value: Any) -> Markup:
    """A URL for `\\href`: `#` and `~` pass as is, `%` is escaped, braces and `\\` dropped."""
    text = re.sub(r"[{}\\]", "", str(value))
    return Markup(text.replace("%", r"\%"))


def _tex_finalize(value: Any) -> Any:
    """Every `<< expression >>` is escaped unless marked with `raw`."""
    if value is None:
        return ""
    return tex_escape(value)


# --- Markdown escaping (spec 010 §4.1) -----------------------------------------------------------

_MD_INLINE = re.compile(r"([\\`*_\[\]<>|~])")
# What starts a block at the beginning of a line: a heading, a quote, a list item, a rule.
_MD_LINE_START = re.compile(r"^(\s*)(#|>|[-+*](?=\s|$)|=+\s*$|\d+(?=[.)](\s|$)))")


def md_escape(value: Any) -> Markup:
    """Text shown literally: `*`, `_` and the like don't turn into markup (line breaks stay)."""
    if isinstance(value, Markup):
        return value
    lines = _MD_INLINE.sub(r"\\\1", str(value)).split("\n")
    return Markup(
        "\n".join(_MD_LINE_START.sub(lambda m: f"{m[1]}\\{m[2]}", s, count=1) for s in lines)
    )


def md_url(value: Any) -> Markup:
    """A URL for `[label](url)`: spaces and parentheses percent-encoded."""
    text = str(value).replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    return Markup(text)


def _md_finalize(value: Any) -> Any:
    """Every `{{ expression }}` is escaped unless marked with `raw`."""
    if value is None:
        return ""
    return md_escape(value)


def _text_finalize(value: Any) -> Any:
    return "" if value is None else value


_BLANK_LINES = re.compile(r"\n{3,}")
_TRAILING_SPACES = re.compile(r"[ \t]+$", re.MULTILINE)


def _tidy(text: str) -> str:
    """Text outputs: no trailing spaces, at most one blank line in a row, a final newline — so
    templates need not count the blank lines their `{% if %}` blocks leave."""
    text = _BLANK_LINES.sub("\n\n", _TRAILING_SPACES.sub("", text))
    return text.strip("\n") + "\n"


# --- rendering -----------------------------------------------------------------------------------


@lru_cache
def _env(engine: Engine) -> SandboxedEnvironment:
    if engine == "html":
        env = SandboxedEnvironment(
            autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True
        )
    elif engine in ("markdown", "text"):
        env = SandboxedEnvironment(
            autoescape=False,
            finalize=_md_finalize if engine == "markdown" else _text_finalize,
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        if engine == "markdown":
            env.filters["md"] = md_escape
            env.filters["mdurl"] = md_url
    else:
        env = SandboxedEnvironment(
            block_start_string="<%",
            block_end_string="%>",
            variable_start_string="<<",
            variable_end_string=">>",
            comment_start_string="<#",
            comment_end_string="#>",
            autoescape=False,
            finalize=_tex_finalize,
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        env.filters["tex"] = tex_escape
        env.filters["texurl"] = tex_url
    env.filters["raw"] = Markup
    return env


def _line(exc: BaseException) -> int | None:
    if isinstance(exc, TemplateSyntaxError):
        return exc.lineno
    tb = exc.__traceback__
    line = None
    while tb is not None:  # the deepest frame of the template code
        if tb.tb_frame.f_code.co_filename == "<template>":
            line = tb.tb_lineno
        tb = tb.tb_next
    return line


def check(engine: Engine, body: str) -> None:
    """Raises `TemplateError` if the template does not compile."""
    try:
        _env(engine).from_string(body)
    except TemplateSyntaxError as exc:
        raise TemplateError(f"строка {exc.lineno}: {exc.message}", exc.lineno) from exc


def render(cv: ResolvedCv, template: Template) -> str:
    """The template's output for the resume: LaTeX, HTML, Markdown or plain text. Text outputs
    have no icons (empty strings)."""
    env = _env(template.engine)
    textual = output_of(template.engine) != "pdf"
    icon = _svg if template.engine == "html" else _tikz
    icons = {k: Markup("") if textual else icon(i) for k, i in ICONS.items()}
    try:
        compiled = env.from_string(template.body)
        out = compiled.render(cv=cv.model_dump(mode="json"), icons=icons)
        return _tidy(out) if textual else out
    except TemplateError:
        raise
    except (JinjaError, Exception) as exc:  # any error of a user's template
        line = _line(exc)
        where = f"строка {line}: " if line else ""
        message = getattr(exc, "message", None) or str(exc)
        raise TemplateError(f"шаблон «{template.name}»: {where}{message}", line) from exc


def render_html(cv: ResolvedCv) -> str:
    """The built-in HTML template."""
    return render(cv, builtin_templates()["builtin:html"])
