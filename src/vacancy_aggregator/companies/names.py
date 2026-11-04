"""Company name keys and duplicate hints (spec 021 §2, §3.2): pure functions.

The normalized string a name is matched by lives in SQL only (`va_company_norm`, migration 0020),
so that Python and the database never disagree; here — the key and the hints.
"""

import re
from difflib import SequenceMatcher

# Legal forms, as whole words (spec §2). Longer first: «акционерное общество» inside
# «закрытое акционерное общество» must not leave «закрытое» behind.
_LEGAL_FORMS = sorted(
    (
        "общество с ограниченной ответственностью",
        "закрытое акционерное общество",
        "открытое акционерное общество",
        "публичное акционерное общество",
        "непубличное акционерное общество",
        "акционерное общество",
        "индивидуальный предприниматель",
        "частное унитарное предприятие",
        "унитарное предприятие",
        "товарищество с ограниченной ответственностью",
        "ооо",
        "зао",
        "оао",
        "пао",
        "нао",
        "ао",
        "ип",
        "тоо",
        "одо",
        "уп",
        "чуп",
        "llc",
        "ltd",
        "limited",
        "inc",
        "gmbh",
        "corp",
        "corporation",
        "llp",
        "b.v.",
        "bv",
    ),
    key=len,
    reverse=True,
)
_LEGAL_FORM_RE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(f) for f in _LEGAL_FORMS) + r")(?!\w)\.?"
)
_NOT_ALNUM_RE = re.compile(r"[\W_]+")
_SPACES_RE = re.compile(r"\s+")


def _lower(name: str) -> str:
    return _SPACES_RE.sub(" ", name.lower().replace("ё", "е")).strip()


def strip_legal_form(name: str) -> str:
    """Lowercased name without legal forms and quotes, words kept: «ЗАО «Водород»» → «водород»."""
    text = _LEGAL_FORM_RE.sub(" ", re.sub(r"[«»\"'„“”]", " ", _lower(name)))
    return _SPACES_RE.sub(" ", text).strip(" ,.;:-–—()")


def key(name: str) -> str:
    """Names with one key are one company (spec §3.1 p.2): legal form, spaces and punctuation
    are dropped. A name that is nothing but a legal form keys by itself."""
    return _NOT_ALNUM_RE.sub("", strip_legal_form(name)) or _NOT_ALNUM_RE.sub("", _lower(name))


def has_legal_form(name: str) -> bool:
    return _LEGAL_FORM_RE.search(_lower(name)) is not None


# --- duplicate hints (spec §3.2) --------------------------------------------------------------

_DIGRAPHS = (("sh", "ш"), ("ch", "ч"), ("zh", "ж"), ("kh", "х"), ("ph", "ф"))
_LATIN = str.maketrans(
    {
        "a": "а", "b": "б", "v": "в", "w": "в", "g": "г", "d": "д", "e": "е", "z": "з",
        "i": "и", "y": "и", "k": "к", "c": "к", "q": "к", "l": "л", "m": "м", "n": "н",
        "o": "о", "p": "п", "r": "р", "s": "с", "t": "т", "u": "у", "f": "ф", "h": "х",
        "x": "кс", "j": "дж",
    }
)  # fmt: skip
# «Огрубление»: vowels that transliterations confuse are one letter.
_COARSE = str.maketrans({"о": "а", "э": "е", "ы": "и", "й": "и", "ц": "тс", "ь": None, "ъ": None})
MIN_TRANSLIT = 4
MIN_PREFIX = 4
MIN_SIMILAR = 5
SIMILARITY = 0.85


def translit_key(company_key: str) -> str:
    """The key in coarse Cyrillic: `vadarod` and `водород` meet at `вадарад`."""
    text = company_key
    for latin, cyrillic in _DIGRAPHS:
        text = text.replace(latin, cyrillic)
    return text.translate(_LATIN).translate(_COARSE)


def is_word_prefix(short: str, long: str) -> bool:
    """`short` (legal form stripped, words kept) is the first word(s) of `long`:
    «сбер» ~ «сбер банк», «ozon» ~ «ozon tech»."""
    if len(short) < MIN_PREFIX or len(long) <= len(short) or not long.startswith(short):
        return False
    return not long[len(short)].isalnum()


def is_similar(a: str, b: str) -> bool:
    """Keys alike enough to be a typo (`brainshells` ~ `brainshels`)."""
    if len(a) < MIN_SIMILAR or len(b) < MIN_SIMILAR:
        return False
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    return (
        matcher.real_quick_ratio() >= SIMILARITY
        and matcher.quick_ratio() >= SIMILARITY
        and matcher.ratio() >= SIMILARITY
    )


DuplicateReason = str  # "translit" | "prefix" | "similar"


def find_duplicates(
    companies: dict[int, list[str]], distinct: set[tuple[int, int]]
) -> dict[tuple[int, int], DuplicateReason]:
    """Pairs of companies that may be one (spec §3.2): `companies` maps id → names, `distinct` —
    pairs `(a, b)`, `a < b`, the user marked different. Pair keys are `(smaller id, larger id)`;
    the first reason found wins (translit, then prefix, then similar)."""
    found: dict[tuple[int, int], DuplicateReason] = {}

    def add(a: int, b: int, reason: DuplicateReason) -> None:
        pair = (a, b) if a < b else (b, a)
        if a != b and pair not in distinct and pair not in found:
            found[pair] = reason

    keys = {cid: {key(n) for n in names} for cid, names in companies.items()}
    by_translit: dict[str, set[int]] = {}
    for cid, ks in keys.items():
        for k in ks:
            if len(k) >= MIN_TRANSLIT:
                by_translit.setdefault(translit_key(k), set()).add(cid)
    for ids in by_translit.values():
        ordered = sorted(ids)
        for i, a in enumerate(ordered):
            for b in ordered[i + 1 :]:
                add(a, b, "translit")

    stripped = {cid: {strip_legal_form(n) for n in names} for cid, names in companies.items()}
    by_stripped: dict[str, set[int]] = {}
    for cid, forms in stripped.items():
        for form in forms:
            by_stripped.setdefault(form, set()).add(cid)
    for cid, forms in stripped.items():
        for form in forms:
            for m in re.finditer(r"[^\w]", form):  # every proper word prefix of the name
                prefix = form[: m.start()].rstrip()
                if len(prefix) >= MIN_PREFIX and is_word_prefix(prefix, form):
                    for other in by_stripped.get(prefix, ()):
                        add(other, cid, "prefix")

    flat = sorted(
        ((k, cid) for cid, ks in keys.items() for k in ks if len(k) >= MIN_SIMILAR),
        key=lambda item: len(item[0]),
    )
    # ratio = 2·matches / (|a| + |b|) ≤ 2·|a| / (|a| + |b|): longer keys past the bound can't pass.
    bound = 2 / SIMILARITY - 1
    for i, (ka, a) in enumerate(flat):
        for kb, b in flat[i + 1 :]:
            if len(kb) > len(ka) * bound:
                break
            if a != b and ka != kb and is_similar(ka, kb):
                add(a, b, "similar")
    return found
