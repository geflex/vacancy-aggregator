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

from vacancy_aggregator.cv.icons import ICONS, Icon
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
            cv=cv.model_dump(mode="json"), icons={k: icon(i) for k, i in ICONS.items()}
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
