"""Rule-based extractors for contacts, company, location, work format, English, tags (spec §3.5)."""

import re
from collections.abc import Iterable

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
_ENGLISH_MENTION = re.compile(r"\b(?:english|eng|англ\w*|английск\w*)\b", re.I)
_CEFR_RE = re.compile(r"\b([ABC][12])\b\+?")
_ENGLISH_WORDS = [
    (r"upper[\s-]?intermediate|upper[\s-]?int\b", "B2"),
    (r"pre[\s-]?intermediate", "A2"),
    (r"\bintermediate\b", "B1"),
    (r"\badvanced\b", "C1"),
    (r"\bproficien\w*", "C2"),
    (r"\bfluent\b|свободн\w*", "C1"),
    (r"\bnative\b|родно\w*", "native"),
    (r"\belementary\b|\bbeginner\b|базов\w*", "A1"),
    (r"разговорн\w*|conversational", "B1"),
]


def _matches(patterns: dict[str, str], text: str) -> list[str]:
    return [name for name, rx in patterns.items() if re.search(rx, text, re.I)]


def extract_work_format(text: str) -> list[str]:
    return _matches(_WORK_FORMATS, text)


def extract_employment(text: str) -> str | None:
    found = _matches(_EMPLOYMENT, text)
    return found[0] if found else None


def extract_seniority(title: str, text: str) -> str | None:
    """The title is authoritative ("Senior Python Developer"); the body is a fallback."""
    for part in (title, text):
        best = None
        for name, rx in _SENIORITY:
            m = re.search(rx, part, re.I)
            if m and (best is None or m.start() < best[1]):
                best = (name, m.start())
        if best:
            return best[0]
    return None


def extract_english(text: str) -> str | None:
    for line in text.splitlines():
        mentioned = bool(_ENGLISH_MENTION.search(line))
        if mentioned and (m := _CEFR_RE.search(line)):
            return m.group(1).upper()
        for rx, level in _ENGLISH_WORDS:
            # "upper-intermediate" is unambiguous; other words need an English mention nearby.
            if re.search(rx, line, re.I) and (mentioned or level == "B2"):
                return level
    return None


# --- location ---------------------------------------------------------------------------------

# canonical name -> pattern (RU/EN, case-insensitive, word stems)
_LOCATIONS: dict[str, str] = {
    "Беларусь": r"беларус\w*|белорус\w*|belarus\w*|\bрб\b",
    "Минск": r"минск\w*|\bminsk\b",
    "Гродно": r"гродн\w*|\bgrodno\b|\bhrodna\b",
    "Брест": r"\bбрест\w*|\bbrest\b",
    "Гомель": r"гомел\w*|\bgomel\b|\bhomel\b",
    "Витебск": r"витебск\w*|\bvitebsk\b",
    "Могилёв": r"могил[её]в\w*|\bmogilev\b|\bmahilyow\b",
    "Россия": r"\bросси\w*|\brussia\b|\bрф\b",
    "Москва": r"\bмоскв\w*|\bmoscow\b|\bмск\b",
    "Санкт-Петербург": r"петербург\w*|\bспб\b|\bpetersburg\b|\bpiter\b|\bпитер\w*",
    "Казань": r"\bказан\w*|\bkazan\b",
    "Новосибирск": r"новосибирск\w*|\bnovosibirsk\b",
    "Екатеринбург": r"екатеринбург\w*|\bекб\b|\byekaterinburg\b",
    "Казахстан": r"казахстан\w*|\bkazakhstan\b",
    "Алматы": r"\bалмат\w*|\balmaty\b",
    "Астана": r"\bастан\w*|\bastana\b",
    "Узбекистан": r"узбекистан\w*|\buzbekistan\b",
    "Ташкент": r"ташкент\w*|\btashkent\b",
    "Грузия": r"\bгрузи\w*|\bgeorgia\b",
    "Тбилиси": r"тбилиси|\btbilisi\b",
    "Армения": r"\bармени\w*|\barmenia\b",
    "Ереван": r"\bереван\w*|\byerevan\b",
    "Сербия": r"\bсерби\w*|\bserbia\b",
    "Белград": r"белград\w*|\bbelgrade\b",
    "Черногория": r"черногори\w*|\bmontenegro\b",
    "Кипр": r"\bкипр\w*|\bcyprus\b|\bлимасол\w*|\blimassol\b",
    "Польша": r"\bпольш\w*|\bpoland\b",
    "Варшава": r"варшав\w*|\bwarsaw\b",
    "Литва": r"\bлитв\w*|\blithuania\b|\bвильн\w*|\bvilnius\b",
    "Латвия": r"\bлатви\w*|\blatvia\b|\bриг[аеу]\b|\briga\b",
    "Эстония": r"эстони\w*|\bestonia\b|\bталлин\w*|\btallinn\b",
    "Германия": r"германи\w*|\bgermany\b|\bберлин\w*|\bberlin\b|\bмюнхен\w*|\bmunich\b",
    "Нидерланды": r"нидерланд\w*|\bnetherlands\b|\bголланди\w*|\bамстердам\w*|\bamsterdam\b",
    "Испания": r"\bиспани\w*|\bspain\b|\bбарселон\w*|\bbarcelona\b|\bмадрид\w*|\bmadrid\b",
    "Португалия": r"португали\w*|\bportugal\b|\bлиссабон\w*|\blisbon\b",
    "Великобритания": r"великобритани\w*|\bбритани\w*|\b(?:uk|united\s+kingdom)\b"
    r"|\bлондон\w*|\blondon\b",
    "Чехия": r"\bчехи[яию]\b|\bczech\w*|\bпраг[аеу]\b|\bprague\b",
    "ОАЭ": r"\bоаэ\b|\buae\b|\bдуба[йе]\w*|\bdubai\b",
    "Турция": r"\bтурци\w*|\bturkey\b|\btürkiye\b|\bстамбул\w*|\bistanbul\b",
    "США": r"\bсша\b|\busa\b|\bunited\s+states\b",
    "Канада": r"\bканад\w*|\bcanada\b",
    "Израиль": r"израил\w*|\bisrael\b",
    "Европа": r"\bевроп\w*|\beurope\b|\b(?:eu|ес)\b|\bemea\b",
}
_LOCATION_RES = {name: re.compile(rx, re.I) for name, rx in _LOCATIONS.items()}


def extract_location(text: str) -> list[str]:
    hits = []
    for name, rx in _LOCATION_RES.items():
        m = rx.search(text)
        if m:
            hits.append((m.start(), name))
    return [name for _, name in sorted(hits)]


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
_TECH: dict[str, str] = {
    "python": r"\bpython\b|\bпитон\w*",
    "django": r"\bdjango\b",
    "fastapi": r"\bfast\s?api\b",
    "flask": r"\bflask\b",
    "golang": r"\bgolang\b|\bgo\s+(?:developer|разработчик|engineer)|\bGo\b(?=[,/ ])",
    "java": r"\bjava\b(?!\s*script)",
    "kotlin": r"\bkotlin\b",
    "scala": r"\bscala\b",
    "javascript": r"\bjavascript\b|\bjs\b",
    "typescript": r"\btypescript\b|\bts\b",
    "node.js": r"\bnode(?:\.?js)?\b",
    "react": r"\breact(?:\.?js)?\b",
    "vue": r"\bvue(?:\.?js)?\b",
    "angular": r"\bangular\b",
    "php": r"\bphp\b",
    "laravel": r"\blaravel\b",
    "c#": r"(?<!\w)c#(?!\w)|\.net\b|\bdotnet\b",
    "c++": r"(?<!\w)c\+\+(?!\w)",
    "rust": r"\brust\b",
    "ruby": r"\bruby\b|\brails\b",
    "swift": r"\bswift\b",
    "ios": r"\bios\b",
    "android": r"\bandroid\b",
    "flutter": r"\bflutter\b",
    "sql": r"\bsql\b",
    "postgresql": r"\bpostgres(?:ql)?\b",
    "mysql": r"\bmysql\b",
    "mongodb": r"\bmongo(?:db)?\b",
    "redis": r"\bredis\b",
    "clickhouse": r"\bclickhouse\b",
    "kafka": r"\bkafka\b",
    "rabbitmq": r"\brabbit\s?mq\b",
    "docker": r"\bdocker\b",
    "kubernetes": r"\bkubernetes\b|\bk8s\b",
    "aws": r"\baws\b",
    "gcp": r"\bgcp\b|google\s+cloud",
    "azure": r"\bazure\b",
    "terraform": r"\bterraform\b",
    "linux": r"\blinux\b",
    "airflow": r"\bairflow\b",
    "spark": r"\bspark\b",
    "pandas": r"\bpandas\b",
    "pytorch": r"\bpytorch\b",
    "tensorflow": r"\btensorflow\b",
    "llm": r"\bllms?\b",
    "ml": r"\bml\b|machine\s+learning|машинн\w+\s+обучени\w*",
    "devops": r"\bdevops\b",
    "qa": r"\bqa\b|тестировщик\w*",
    "1c": r"\b1[сc]\b",
}
_TECH_RES = {name: re.compile(rx, re.I if name != "golang" else 0) for name, rx in _TECH.items()}


def extract_tags(text: str) -> list[str]:
    tags = [f"#{t.lower()}" for t in _HASHTAG_RE.findall(text)]
    tags += [name for name, rx in _TECH_RES.items() if rx.search(text)]
    return _unique_ci(tags)


def _unique_ci(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out
