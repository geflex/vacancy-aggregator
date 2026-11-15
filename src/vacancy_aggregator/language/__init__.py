"""The language of a vacancy's text (spec 030 §4).

fastText `lid.176.ftz` (CC-BY-SA 3.0, https://fasttext.cc/docs/en/language-identification.html)
over paragraphs: a bilingual post gets both languages, each by its share of the letters (§4.2).
"""

import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

MODEL = Path(__file__).with_name("lid.176.ftz")
# Of the model and the rules below: a new one re-extracts the stored vacancies (spec 030 §4.1).
VERSION = "lid176.1"

# What is not language: links, emails, handles, hashtags, phone numbers, code blocks (§4.2 p.1).
_NOISE = re.compile(
    r"```.*?```"
    r"|https?://\S+|www\.\S+"
    r"|\S+@\S+\.\S+"
    r"|[@#][\w.]+"
    r"|\+?\d[\d\s()\-]{6,}\d",
    re.S,
)
_LETTER = re.compile(r"[^\W\d_]")

# A paragraph shorter than this joins the next one: a short line says little about its language.
MIN_PARAGRAPH = 40
# With fewer letters in all, the language is not determined (§4.2 p.4).
MIN_TEXT = 100
# A paragraph the model is less sure about counts for no language.
MIN_CONFIDENCE = 0.5


@lru_cache(maxsize=1)
def _model() -> Any:
    import fasttext  # type: ignore[import-untyped]  # fasttext-predict, loaded on first use

    return fasttext.load_model(str(MODEL))


def _letters(text: str) -> int:
    return len(_LETTER.findall(text))


def paragraphs(text: str) -> list[str]:
    """Lines of the cleaned text, short ones joined to the next (the last — to the previous)."""
    result: list[str] = []
    pending = ""
    for line in _NOISE.sub(" ", text).splitlines():
        line = " ".join(line.split())
        if not line:
            continue
        pending = f"{pending} {line}".strip()
        if _letters(pending) >= MIN_PARAGRAPH:
            result.append(pending)
            pending = ""
    if pending:
        if result:
            result[-1] = f"{result[-1]} {pending}"
        else:
            result.append(pending)
    return result


def shares(text: str) -> dict[str, float]:
    """`{code: share of the letters}` of the paragraphs the model is sure about, largest first;
    empty when there is too little text."""
    if _letters(_NOISE.sub(" ", text)) < MIN_TEXT:
        return {}
    model = _model()
    counts: Counter[str] = Counter()
    for paragraph in paragraphs(text):
        (label,), (probability,) = model.predict(paragraph, k=1)
        if probability >= MIN_CONFIDENCE:
            counts[label.removeprefix("__label__")] += _letters(paragraph)
    total = sum(counts.values())
    if total < MIN_TEXT:
        return {}
    return {code: n / total for code, n in counts.most_common()}


def detect_languages(text: str, min_share: float) -> list[str]:
    """Languages of the text with a share of at least `min_share`, the main one first; empty —
    not determined (§4.2)."""
    return [code for code, share in shares(text).items() if share >= min_share]


def allowed(languages: list[str] | None, allowed_codes: list[str]) -> bool:
    """On an allowed language: one of its languages is allowed; not determined — always (§5)."""
    return not languages or any(code in allowed_codes for code in languages)


__all__ = ["VERSION", "allowed", "detect_languages", "paragraphs", "shares"]
