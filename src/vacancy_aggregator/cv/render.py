"""A resolved resume through a template: HTML or LaTeX source (spec 009 §6, spec 010 §2, §3).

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

from vacancy_aggregator.cv.resolve import ResolvedCv

type Engine = Literal["latex", "html"]

ENGINES: tuple[Engine, ...] = ("latex", "html")
SOURCE_TYPES: dict[Engine, tuple[str, str]] = {
    "latex": (".tex", "application/x-tex"),
    "html": (".html", "text/html"),
}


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
    ]
    return {t.id: t for t in out}


class TemplateError(Exception):
    """A template that does not compile or render; `line` — in the template, if known."""

    def __init__(self, message: str, line: int | None = None) -> None:
        self.line = line
        super().__init__(message)


# --- icons ---------------------------------------------------------------------------------------


def _circle(cx: float, cy: float, r: float) -> str:
    return f"M{cx - r} {cy}a{r} {r} 0 1 0 {2 * r} 0a{r} {r} 0 1 0 {-2 * r} 0z"


# Outline icons in the spirit of Tabler (MIT), 24×24, as SVG path data only: the same paths are
# drawn by the browser and by TikZ (`svg.path`), so the LaTeX source needs no image files.
ICON_PATHS: dict[str, str] = {
    "location": "M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z " + _circle(12, 9.5, 2.5),
    "telegram": "M15 10l-4 4 6 6 4-16-18 7 4 2 2 6 3-4",
    "email": "M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z M3 7l9 6 9-6",
    "phone": (
        "M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"
    ),
    "linkedin": (
        "M6 4h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z "
        "M8 11v5 M8 8v0.01 M12 16v-5 M16 16v-3a2 2 0 0 0-4 0"
    ),
    "github": (
        "M9 19c-4.3 1.4-4.3-2.5-6-3 M15 21v-3.5c0-1 0.1-1.4-0.5-2 2.8-0.3 5.5-1.4 5.5-6"
        "a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-0.1-3.2s-1.1-0.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0"
        "C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-0.1 3.2A4.6 4.6 0 0 0 4 9.5c0 4.6 2.7 5.7 5.5 6"
        "-0.6 0.6-0.6 1.2-0.5 2V21"
    ),
    "site": (
        _circle(12, 12, 9)
        + " M3.6 9h16.8 M3.6 15h16.8 M12 3a15 15 0 0 1 0 18 M12 3a15 15 0 0 0 0 18"
    ),
    "other": (
        "M10 14a3.5 3.5 0 0 0 5 0l4-4a3.5 3.5 0 0 0-5-5l-0.5 0.5 "
        "M14 10a3.5 3.5 0 0 0-5 0l-4 4a3.5 3.5 0 0 0 5 5l0.5-0.5"
    ),
}


def _svg(path: str) -> Markup:
    return Markup(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="{path}"/></svg>'
    )


def _tikz(path: str) -> Markup:
    return Markup(f"\\cvicon{{{path}}}")  # \cvicon is defined by the template's preamble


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


# --- rendering -----------------------------------------------------------------------------------


@lru_cache
def _env(engine: Engine) -> SandboxedEnvironment:
    if engine == "html":
        env = SandboxedEnvironment(
            autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True
        )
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
    """The template's source for the resume: HTML or LaTeX."""
    env = _env(template.engine)
    icon = _svg if template.engine == "html" else _tikz
    try:
        compiled = env.from_string(template.body)
        return compiled.render(
            cv=cv.model_dump(mode="json"), icons={k: icon(p) for k, p in ICON_PATHS.items()}
        )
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
