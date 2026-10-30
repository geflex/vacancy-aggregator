"""A resolved resume as HTML (spec 009 §6): the same page is the preview and the PDF."""

from functools import lru_cache

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from vacancy_aggregator.cv.resolve import ResolvedCv


def _icon(body: str) -> str:
    return (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{body}</svg>'
    )


# Outline icons in the spirit of Tabler (MIT); one per contact kind.
ICONS = {
    "location": _icon(
        '<path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/>'
        '<circle cx="12" cy="9.5" r="2.5"/>'
    ),
    "telegram": _icon('<path d="M15 10l-4 4 6 6 4-16-18 7 4 2 2 6 3-4"/>'),
    "email": _icon('<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>'),
    "phone": _icon(
        '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6'
        'a2 2 0 0 1 2-2"/>'
    ),
    "linkedin": _icon(
        '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 11v5M8 8v.01M12 16v-5'
        'M16 16v-3a2 2 0 0 0-4 0"/>'
    ),
    "github": _icon(
        '<path d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6'
        "a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0"
        "C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-.1 3.2A4.6 4.6 0 0 0 4 9.5c0 4.6 2.7 5.7 5.5 6"
        '-.6.6-.6 1.2-.5 2V21"/>'
    ),
    "site": _icon(
        '<circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8M12 3a15 15 0 0 1 0 18'
        'M12 3a15 15 0 0 0 0 18"/>'
    ),
    "other": _icon(
        '<path d="M10 14a3.5 3.5 0 0 0 5 0l4-4a3.5 3.5 0 0 0-5-5l-.5.5"/>'
        '<path d="M14 10a3.5 3.5 0 0 0-5 0l-4 4a3.5 3.5 0 0 0 5 5l.5-.5"/>'
    ),
}


@lru_cache
def _env() -> Environment:
    return Environment(
        loader=PackageLoader("vacancy_aggregator.cv", "templates"),
        autoescape=select_autoescape(["html"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def render_html(cv: ResolvedCv) -> str:
    return _env().get_template("cv.html").render(cv=cv, icons=ICONS)
