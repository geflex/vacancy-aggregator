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
