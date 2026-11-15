"""Where in the text the extractor's values are mentioned (spec 008 §4, §5).

Every match of the same rules `extract_metadata` uses, so highlighting a value and picking skills
from a fragment agree with extraction. Positions are in UTF-16 code units, as browser strings.
"""

import re
from dataclasses import dataclass
from itertools import accumulate

from vacancy_aggregator.extract.rules import (
    _CEFR_RE,
    _EMPLOYMENT,
    _ENGLISH_WORDS,
    _WORK_FORMATS,
    cefr,
    english_mentioned,
    seniority_matches,
)
from vacancy_aggregator.extract.salary import _BY_CODE
from vacancy_aggregator.places import PlaceRegistry, current_places
from vacancy_aggregator.skills import Registry, current_registry


@dataclass(frozen=True)
class Mention:
    field: str
    value: str
    start: int
    end: int


def utf16_offsets(text: str) -> list[int]:
    """Code point index -> UTF-16 index (one entry past the end too)."""
    return [0, *accumulate(2 if ord(c) > 0xFFFF else 1 for c in text)]


def _finditer(field: str, patterns: dict[str, re.Pattern[str]], text: str) -> list[Mention]:
    return [
        Mention(field, value, m.start(), m.end())
        for value, rx in patterns.items()
        for m in rx.finditer(text)
        if m.end() > m.start()
    ]


_COMPILED = {
    "work_format": {v: re.compile(rx, re.I) for v, rx in _WORK_FORMATS.items()},
    "employment": {v: re.compile(rx, re.I) for v, rx in _EMPLOYMENT.items()},
    "salary_currency": {
        code: re.compile(rf"(?<![a-zа-яё])(?:{rx})(?![a-zа-яё])", re.I)
        for code, rx in _BY_CODE.items()
    },
}


def _english(text: str) -> list[Mention]:
    found = []
    line_start = 0
    for line in text.splitlines(keepends=True):
        mentioned = english_mentioned(line)
        if mentioned:
            found += [
                Mention(
                    "english_level",
                    cefr(m.group(1)),
                    line_start + m.start(),
                    line_start + m.end(),
                )
                for m in _CEFR_RE.finditer(line)
            ]
        for rx, level in _ENGLISH_WORDS:
            if mentioned or level == "B2":
                found += [
                    Mention("english_level", level, line_start + m.start(), line_start + m.end())
                    for m in re.finditer(rx, line, re.I)
                ]
        line_start += len(line)
    return found


def find_mentions(
    text: str, registry: Registry | None = None, places: PlaceRegistry | None = None
) -> list[Mention]:
    """All mentions in text order; `start`/`end` in UTF-16 code units. Places are mentions of
    both `location` and `place` (spec 022 §3.2)."""
    registry = registry if registry is not None else current_registry()
    places = places if places is not None else current_places()
    found = [Mention("skills", name, start, end) for name, start, end in registry.mentions(text)]
    for name, start, end in places.mentions(text):
        found += [Mention("location", name, start, end), Mention("place", name, start, end)]
    for field, patterns in _COMPILED.items():
        found += _finditer(field, patterns, text)
    found += [
        Mention("seniority", name, start, end) for name, start, end in seniority_matches(text)
    ]
    found += _english(text)
    utf16 = utf16_offsets(text)
    return sorted(
        (Mention(m.field, m.value, utf16[m.start], utf16[m.end]) for m in found),
        key=lambda m: (m.start, -m.end, m.field),
    )
