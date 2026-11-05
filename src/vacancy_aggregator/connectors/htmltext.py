"""HTML -> plain text for descriptions (FTS, similarity, extraction)."""

import html as html_lib
import re

from selectolax.lexbor import LexborHTMLParser as HTMLParser

_BLOCK_TAGS = (
    "p",
    "div",
    "li",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "section",
    "ul",
    "ol",
)


def html_to_text(html: str | None) -> str:
    if not html:
        return ""
    tree = HTMLParser(html)
    for tag in tree.css("script, style, noscript"):
        tag.decompose()
    for tag in tree.css(",".join(_BLOCK_TAGS)):
        if tag.tag == "li":
            tag.insert_before("\n• ")
        elif tag.tag == "br":
            tag.insert_before("\n")
        else:
            tag.insert_before("\n")
            tag.insert_after("\n")
    text = (tree.body or tree.root).text(separator="") if (tree.body or tree.root) else ""
    # Some sources double-escape entities ("&amp;#xa;"): decode what is left after parsing.
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# --- links without a scheme (spec 001 §8.3, B71) ------------------------------------------------

_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
_DOMAIN = re.compile(r"^(?:[\w-]+\.)+[^\W\d_]{2,}(?::\d+)?(?:[/?#]\S*)?$")
_EMAIL = re.compile(r"^[^\s@/:]+@(?:[\w-]+\.)+[^\W\d_]{2,}$")
_HREF = re.compile(r'(<a\b[^>]*?\bhref=")([^"]*)(")', re.I)


def absolute_href(href: str) -> str | None:
    """A link's `href` a browser won't take for a path inside the app.

    Telegram sends the text it recognised as a link (`spec.example.com/r/1`, `hh.ru`,
    `info@example.com`) without a scheme. Such an `href` gets `https://` or `mailto:`; one that
    starts with a scheme, `/`, `#` or `?` stays; anything else — None (drop the link).
    """
    value = href.strip()
    if not value or value[0] in "/#?":
        return value
    if _DOMAIN.match(value):  # before the scheme: `hh.ru:8080/x` looks like one
        return f"https://{value}"
    if _EMAIL.match(value):
        return f"mailto:{value}"
    if _SCHEME.match(value):
        return value
    return None


def fix_hrefs(html: str) -> str:
    """`absolute_href` for every `<a href="…">` that can be fixed; the rest stay as they are."""

    def repl(m: re.Match[str]) -> str:
        fixed = absolute_href(html_lib.unescape(m.group(2)))
        return m.group(0) if fixed is None else f"{m.group(1)}{html_lib.escape(fixed)}{m.group(3)}"

    return _HREF.sub(repl, html)
