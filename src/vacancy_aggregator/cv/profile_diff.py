"""What differs between two profile documents (spec 024 §4).

The divergence report (spec 017 §7) compares resolved resumes: one language, one level. A profile
holds all of them, so here the documents themselves are walked, field by field.
"""

from typing import Any

from pydantic import BaseModel, ValidationError

from vacancy_aggregator.cv.divergence import Change, Divergence
from vacancy_aggregator.cv.model import DEFAULT_LABELS, Profile, Text

OTHER = "Прочее"  # a field without a caption below is still reported, here

_TOP: dict[str, tuple[str, str]] = {
    "name": ("Шапка", "имя"),
    "location": ("Шапка", "локация"),
    "contacts": ("Шапка", "контакт"),
    "about": ("Шапка", "«О себе»"),
    "about_by_level": ("Шапка", "«О себе»"),
    "companies": ("Опыт", ""),
    "education": ("Образование", ""),
    "languages": ("Языки", ""),
    "skill_categories": ("Навыки", "категория"),
    "skill_options": ("Навыки", "настройки навыка"),
    "core_skills": ("Навыки", "основные навыки"),
    "locations": ("Справочники", "локация"),
    "levels": ("Справочники", "уровень"),
    "labels": ("Справочники", "подпись"),
    "directions": ("Направления", "направление"),
}

_FIELDS: dict[tuple[str, str], str] = {
    ("Contact", "kind"): "тип",
    ("Contact", "label"): "подпись",
    ("Contact", "url"): "ссылка",
    ("Contact", "off_by_default"): "выключен по умолчанию",
    ("Company", "off_by_default"): "выключен по умолчанию",
    ("Project", "off_by_default"): "выключен по умолчанию",
    ("Achievement", "off_by_default"): "выключен по умолчанию",
    ("Education", "off_by_default"): "выключен по умолчанию",
    ("Language", "off_by_default"): "выключен по умолчанию",
    ("SkillCategory", "off_by_default"): "выключен по умолчанию",
    ("Location", "name"): "",
    ("LevelInfo", "position"): "должность",
    ("LevelInfo", "title"): "заголовок",
    ("LevelInfo", "grade"): "грейд",
    ("Company", "name"): "название",
    ("Company", "location"): "локация",
    ("Company", "start"): "начало",
    ("Company", "end"): "окончание",
    ("Company", "positions"): "должность",
    ("Company", "stack"): "стек",
    ("Company", "projects"): "проект",
    ("Company", "achievements"): "достижение",
    ("Position", "title"): "название",
    ("Project", "text"): "",
    ("Achievement", "text"): "",
    ("Achievement", "levels"): "уровни",
    ("Achievement", "skills"): "навыки",
    ("Achievement", "project"): "проект",
    ("Education", "name"): "название",
    ("Education", "qualification"): "квалификация",
    ("Education", "location"): "локация",
    ("Education", "start"): "начало",
    ("Education", "end"): "окончание",
    ("Language", "name"): "название",
    ("Language", "level"): "уровень",
    ("SkillCategory", "name"): "название",
    ("SkillCategory", "skills"): "навыки",
    ("SkillOptions", "hide_in_skills"): "скрыт в «Навыках»",
    ("SkillOptions", "hide_in_stacks"): "скрыт в стеках",
    ("SkillOptions", "exclude"): "исключён",
    ("SkillOptions", "alias"): "псевдоним",
    ("Position", "by_direction"): "название по направлению",
    ("Achievement", "directions"): "направления",
    ("Direction", "specialization"): "специализация",
    ("Direction", "title"): "написание",
    ("Direction", "levels"): "заголовок по уровню",
    ("Direction", "about"): "«О себе»",
    ("Direction", "about_by_level"): "«О себе» по уровню",
    ("Direction", "skill_options"): "настройки навыков",
    ("Direction", "skill_categories"): "группы навыков",
    ("Direction", "category_order"): "порядок групп",
    ("DirectionLevel", "title"): "заголовок",
}

_ORDER = "порядок изменён"


def _plain(text: Text) -> str:
    return text.ru or text.en or ""


def _short(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _title(item: Any) -> str:
    for attr in ("text", "name", "label", "level", "specialization", "id"):
        value = getattr(item, attr, None)
        shown = _plain(value) if isinstance(value, Text) else value
        if shown:
            return str(shown)
    return ""


def _key(item: Any) -> str:
    """How an element is matched between the versions: by id; a position has only its level."""
    return getattr(item, "id", None) or getattr(item, "level", None) or repr(item)


class _Diff:
    def __init__(self, old: Profile, new: Profile) -> None:
        self.out: list[Change] = []
        self.places = {loc.id: _plain(loc.name) for p in (old, new) for loc in p.locations}
        self.projects = {
            project.id: _plain(project.text)
            for p in (old, new)
            for company in p.companies
            for project in company.projects
        }

    def add(
        self, section: str, path: list[str], before: str | None, after: str | None, tail: str = ""
    ) -> None:
        kind = "added" if before is None else "removed" if after is None else "changed"
        what = " — ".join(p for p in path if p) + tail
        self.out.append(Change(kind=kind, section=section, what=what, before=before, after=after))

    def show(self, field: str, value: Any) -> str | None:
        """As the user sees it: a place's name, not its id."""
        if value is None:
            return "по настоящее время" if field == "end" else None
        if isinstance(value, bool):
            return "да" if value else "нет"
        if field == "location":
            return self.places.get(value, value)
        if field == "project":
            return _short(self.projects.get(value, value))
        return str(value)

    def compare(self, section: str, path: list[str], field: str, old: Any, new: Any) -> None:
        if old == new:
            return
        sample = new if new is not None else old
        if isinstance(sample, Text):
            self.text(section, path, old or Text(), new or Text())
        elif isinstance(sample, BaseModel):
            self.model(section, path, old, new)
        elif isinstance(sample, dict):
            self.mapping(section, path, field, old or {}, new or {})
        elif isinstance(sample, list):
            self.listing(section, path, old or [], new or [])
        else:
            self.add(section, path, self.show(field, old), self.show(field, new))

    def text(self, section: str, path: list[str], old: Text, new: Text) -> None:
        for lang in ("ru", "en"):
            before, after = getattr(old, lang), getattr(new, lang)
            if before != after:
                self.add(section, path, before, after, tail=f" ({lang.upper()})")

    def model(self, section: str, path: list[str], old: Any, new: Any) -> None:
        sample = new if new is not None else old
        cls = type(sample)
        if old is None or new is None:
            try:
                blank = cls()
            except ValidationError:  # nothing to compare with: the whole element came or went
                self.add(
                    section,
                    path,
                    None if old is None else _title(old),
                    None if new is None else _title(new),
                )
                return
            old = blank if old is None else old
            new = blank if new is None else new
        for name in cls.model_fields:
            if name == "id":
                continue
            key = (cls.__name__, name)
            known = key in _FIELDS
            self.compare(
                section if known else OTHER,
                [*path, _FIELDS.get(key, name)],
                name,
                getattr(old, name),
                getattr(new, name),
            )

    def mapping(self, section: str, path: list[str], field: str, old: dict, new: dict) -> None:
        for key in [*old, *(k for k in new if k not in old)]:
            caption = f"«{DEFAULT_LABELS[key].ru}»" if field == "labels" else str(key)
            self.compare(section, [*path, caption], "", old.get(key), new.get(key))

    def listing(self, section: str, path: list[str], old: list, new: list) -> None:
        if isinstance((old or new)[0], BaseModel):
            self.items(section, path, old, new)
            return
        before, after = ", ".join(map(str, old)), ", ".join(map(str, new))
        reordered = sorted(map(str, old)) == sorted(map(str, new))
        self.add(section, [*path, _ORDER] if reordered else path, before, after)

    def items(self, section: str, path: list[str], old: list, new: list) -> None:
        head, label = path[:-1], path[-1]
        before = {_key(i): i for i in old}
        after = {_key(i): i for i in new}
        for key, item in after.items():
            title = _title(item)
            if key not in before:
                self.add(section, [*head, label or title], None, title)
                continue
            element = f"{label} «{_short(title)}»" if label else title
            self.model(section, [*head, element], before[key], item)
        for key, item in before.items():
            if key not in after:
                title = _title(item)
                self.add(section, [*head, label or title], title, None)
        kept_old = [k for k in before if k in after]
        kept_new = [k for k in after if k in before]
        if kept_old != kept_new:
            self.add(
                section,
                [*head, label, _ORDER],
                ", ".join(_title(before[k]) for k in kept_old),
                ", ".join(_title(after[k]) for k in kept_new),
            )


def profile_diff(old: Profile, new: Profile) -> Divergence:
    """From `old` to `new`, in the shape of the divergence report so the UI shows it the same."""
    diff = _Diff(old, new)
    for name in Profile.model_fields:
        section, label = _TOP.get(name, (OTHER, name))
        diff.compare(section, [label], name, getattr(old, name), getattr(new, name))
    return Divergence(
        changes=diff.out,
        skills_added=[],
        skills_removed=[],
        orphans=[],
        new_errors=[],
        text_diff="",
    )
