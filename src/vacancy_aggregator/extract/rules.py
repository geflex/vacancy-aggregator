"""Rule-based extractors for contacts, company, location, work format, English, tags (spec §3.5).

Skills are found by the skills registry (spec 007), places — by the places registry (spec 022)."""

import re
from collections.abc import Iterable

from vacancy_aggregator.places.registry import PlaceRegistry

# --- contacts ---------------------------------------------------------------------------------

_USERNAME_RE = re.compile(r"(?<![\w@/.])@([A-Za-z][A-Za-z0-9_]{3,31})(?![\w@])")
_TME_RE = re.compile(
    r"(?:https?://)?(?:t|telegram)\.me/([A-Za-z][A-Za-z0-9_]{3,31})(?![\w/])", re.I
)
_TME_INVITE_RE = re.compile(r"(?:https?://)?t\.me/(?:\+|joinchat/)[\w-]+", re.I)
_EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?![\w])", re.I)
_PHONE_RE = re.compile(r"(?<![\w+])\+\d[\d\s()\-]{8,18}\d(?!\d)")
_FORM_RE = re.compile(
    r"https?://(?:forms\.gle/[\w-]+|docs\.google\.com/forms/[\w/\-?=&.]+|forms\.yandex\.\w+/[\w/\-?=&.]+"
    r"|tally\.so/r/[\w-]+|airtable\.com/shr\w+)",
    re.I,
)
# Bots and service accounts that are not a recruiter contact.
_IGNORED_USERNAMES = {"gmail", "mail", "yandex", "everyone", "channel", "admin"}


def extract_contacts(text: str, ignore: Iterable[str] = ()) -> list[str]:
    ignored = {u.lower().lstrip("@") for u in ignore} | _IGNORED_USERNAMES
    found: list[str] = []
    text_wo_emails = _EMAIL_RE.sub(" ", text)
    for name in [*_USERNAME_RE.findall(text_wo_emails), *_TME_RE.findall(text)]:
        if name.lower() not in ignored and not name.lower().endswith("bot"):
            found.append(f"@{name}")
    found += _EMAIL_RE.findall(text)
    found += [re.sub(r"[\s()\-]", "", p) for p in _PHONE_RE.findall(text)]
    found += _TME_INVITE_RE.findall(text)
    found += _FORM_RE.findall(text)
    return _unique_ci(found)


# --- work format / employment / seniority / english -------------------------------------------

_WORK_FORMATS = {
    "remote": r"\bremote\b|\bудал[её]н\w*|\bудаленк\w*|\bдистанц\w*|\bwfh\b|work\s+from\s+home|"
    r"\bfully\s+distributed\b",
    "office": r"\bофис\w*|\boffice\b|\bon-?site\b|\bin-office\b",
    "hybrid": r"\bгибрид\w*|\bhybrid\b",
}
_EMPLOYMENT = {
    "full": r"full[\s-]?time|полн\w+\s+занятост\w*|\bполный\s+день\b|fulltime",
    "part": r"part[\s-]?time|частичн\w+\s+занятост\w*|неполн\w+\s+(?:занятост|день)\w*",
    "project": r"\bпроектн\w*|\bfreelance\b|\bфриланс\w*|\bcontract\b|\bконтракт\w*",
    "internship": r"\binternship\b|\bстажировк\w*",
}
_SENIORITY = [
    ("lead", r"\b(?:team\s?lead|tech\s?lead|тимлид\w*|техлид\w*|lead|head\s+of|руководител\w*)\b"),
    ("senior", r"\b(?:senior|sr\.?|сеньор\w*|синьор\w*|ведущ\w+)\b"),
    ("middle", r"\b(?:middle|mid|мидл\w*)\b"),
    ("junior", r"\b(?:junior|jr\.?|джун\w*|младш\w+)\b"),
    ("intern", r"\b(?:intern|trainee|стаж[её]р\w*)\b"),
]
# "менторство младших разработчиков", "mentoring junior engineers": whom the vacancy mentors, not
# its grade (backlog B64) — a lower grade up to three words after a mentoring word is not a grade.
_MENTORED = {"junior", "intern"}
_MENTORING_BEFORE = re.compile(
    r"\b(?:ментор\w*|наставни\w*|обуч\w*|помо[гщч]\w*|курир\w*|развив\w*|развити\w*|"
    r"mentor\w*|coach\w*|guid\w*|train\w*|help\w*|support\w*|onboard\w*)"
    r"(?:\W+\w+){0,3}\W+$",
    re.I,
)
_ENGLISH_MENTION = re.compile(r"\b(?:english|eng|англ\w*|английск\w*)\b", re.I)
# Cyrillic А/В/С look the same and get typed instead ("В2-С2").
_CEFR_RE = re.compile(r"\b([ABCАВС][12])\b\+?")
_LATIN = str.maketrans("АВС", "ABC")
# A line that is only a level ("B1+", "уровень B2"): a separate line under «Английский:» or a
# fragment picked in the text (spec 008 §3) — the level of English without the word "English".
_LEVEL_LINE = re.compile(r"^\W*(?:(?:уровень|level)\W+)?[ABCАВС][12]\b[+-]?\W*$", re.I)
# "Proficiency" is a caption ("English proficiency: …"), not a level (backlog B63); Russian
# stems start at a word boundary — "родн" is inside "междуНАРОДНой".
_ENGLISH_WORDS = [
    (r"upper[\s-]?intermediate|upper[\s-]?int\b", "B2"),
    (r"pre[\s-]?intermediate", "A2"),
    (r"\bintermediate\b", "B1"),
    (r"\badvanced\b", "C1"),
    (r"\bproficient\b", "C1"),
    (r"\bfluent\b|\bсвободн\w*", "C1"),
    (r"\bnative\b|\bродн\w*", "native"),
    (r"\belementary\b|\bbeginner\b|\bбазов\w*", "A1"),
    (r"\bразговорн\w*|\bconversational\b", "B1"),
]


def _matches(patterns: dict[str, str], text: str) -> list[str]:
    return [name for name, rx in patterns.items() if re.search(rx, text, re.I)]


def extract_work_format(text: str) -> list[str]:
    return _matches(_WORK_FORMATS, text)


def extract_employment(text: str) -> str | None:
    found = _matches(_EMPLOYMENT, text)
    return found[0] if found else None


def seniority_matches(text: str) -> list[tuple[str, int, int]]:
    """`(grade, start, end)` of every grade mention, except mentored ones (B64)."""
    found = []
    for name, rx in _SENIORITY:
        for m in re.finditer(rx, text, re.I):
            line_start = text.rfind("\n", 0, m.start()) + 1
            if name in _MENTORED and _MENTORING_BEFORE.search(text, line_start, m.start()):
                continue
            found.append((name, m.start(), m.end()))
    return found


def extract_seniority(title: str, text: str) -> str | None:
    """The title is authoritative ("Senior Python Developer"); the body is a fallback."""
    for part in (title, text):
        if found := seniority_matches(part):
            return min(found, key=lambda f: f[1])[0]
    return None


def cefr(level: str) -> str:
    """A matched level of `_CEFR_RE` in Latin letters."""
    return level.upper().translate(_LATIN)


def english_mentioned(line: str) -> bool:
    """English is named in the line, or the line is only a level (`_LEVEL_LINE`)."""
    return bool(_ENGLISH_MENTION.search(line) or _LEVEL_LINE.match(line.strip()))


def extract_english(text: str) -> str | None:
    for line in text.splitlines():
        mentioned = english_mentioned(line)
        if mentioned and (m := _CEFR_RE.search(line)):
            return cefr(m.group(1))
        for rx, level in _ENGLISH_WORDS:
            # "upper-intermediate" is unambiguous; other words need an English mention nearby.
            if re.search(rx, line, re.I) and (mentioned or level == "B2"):
                return level
    return None


def normalize_english(value: str) -> str | None:
    """A level of English from a value of its own: «B1+», «В2», «Upper-Intermediate»,
    «свободный» (spec 047 §4.2). The same rules as `extract_english`, without the text."""
    text = " ".join(value.split())
    if m := _CEFR_RE.search(text.upper()):
        return cefr(m.group(1))
    for rx, level in _ENGLISH_WORDS:
        if re.search(rx, text, re.I):
            return level
    return None


# --- location ---------------------------------------------------------------------------------


def extract_location(text: str, places: PlaceRegistry) -> list[str]:
    """Names of the places registry mentioned in the text (spec 022 §3.2), by the first mention."""
    return places.find(text)


# --- company ----------------------------------------------------------------------------------

_DECOR_RE = re.compile(r"[*_`~|>\[\]]|[\U0001F000-\U0001FAFF☀-➿️]")
_COMPANY_LINE_RE = re.compile(
    r"^\s*(?:🏢|🏬|🏦)?\s*(?:компания|company|работодатель|employer|организация|client|клиент)"
    r"\s*[:—–-]\s*(?P<name>.+)$",
    re.I | re.M,
)
_COMPANY_PHRASES = [
    re.compile(
        r"(?i:\bв|\bдля)\s+(?i:компани[июяей]|продуктов\w*\s+компани\w+|стартап\w*|команд\w+)\s+"
        r"[«\"“]?(?P<name>[A-ZА-ЯЁ][\w&.+\-]*(?:\s+[A-ZА-ЯЁ][\w&.+\-]*){0,2})[»\"”]?"
    ),
    re.compile(r"^\s*(?P<name>[A-Z][\w&.+\-]*(?:\s+[A-Z][\w&.+\-]*){0,2})\s+is\s+hiring", re.M),
    re.compile(r"\bjoin\s+(?P<name>[A-Z][\w&.+\-]*(?:\s+[A-Z][\w&.+\-]*){0,2})\b"),
    re.compile(r"#(?:company|компания)_?(?P<name>\w+)", re.I),
]
_COMPANY_STOP = {"we", "our", "the", "us", "a", "an", "it", "мы", "наш", "нашу", "наша"}


def _clean_company(name: str) -> str | None:
    name = _DECOR_RE.sub("", name).strip(" .,:;!-—–\"'«»“”()")
    name = re.split(r"\s+[—–|]\s+|\s*[,(]\s*|\s+-\s+", name)[0].strip()
    if not name or len(name) > 60 or name.lower() in _COMPANY_STOP:
        return None
    return name


def extract_company(text: str) -> str | None:
    if (m := _COMPANY_LINE_RE.search(text)) and (name := _clean_company(m["name"])):
        return name
    for rx in _COMPANY_PHRASES:
        if (m := rx.search(text)) and (name := _clean_company(m["name"])):
            return name
    return None


# --- tags -------------------------------------------------------------------------------------

_HASHTAG_RE = re.compile(r"(?<![\w#])#([^\W\d_][\w]{1,39})")


def extract_tags(text: str) -> list[str]:
    """Hashtags only: technologies are skills now (spec 007 §3.1)."""
    return _unique_ci(f"#{t.lower()}" for t in _HASHTAG_RE.findall(text))


def _unique_ci(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out
