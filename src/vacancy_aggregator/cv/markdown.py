"""The resolved resume as Markdown (spec 010 §4.1): a built-in layout, the same for every variant
and template. Pure: `ResolvedCv` in, text out. Page breaks, alignment and icons are not shown."""

import re

from vacancy_aggregator.cv.resolve import RCompany, RContact, ResolvedCv

_INLINE = re.compile(r"([\\`*_\[\]<>|~])")
# What starts a block at the beginning of a line: a heading, a quote, a list item, a rule.
_LINE_START = re.compile(r"^(\s*)(#|>|[-+*](?=\s|$)|=+\s*$|\d+(?=[.)](\s|$)))")


def md_escape(text: str) -> str:
    """Text shown literally: `*`, `_` and the like don't turn into markup (line breaks stay)."""
    lines = []
    for line in _INLINE.sub(r"\\\1", text).split("\n"):
        lines.append(_LINE_START.sub(lambda m: f"{m[1]}\\{m[2]}", line, count=1))
    return "\n".join(lines)


def _url(url: str) -> str:
    return url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def _contact(c: RContact) -> str:
    return f"[{md_escape(c.label)}]({_url(c.url)})" if c.url else md_escape(c.label)


def _company(c: RCompany, labels: dict[str, str]) -> list[str]:
    head = " — ".join(md_escape(x) for x in (c.name, c.position) if x)
    out = [f"### {head}"]
    if sub := " · ".join(md_escape(x) for x in (c.location, c.dates) if x):
        out += ["", f"*{sub}*"]
    if len(c.projects) == 1:
        out += [
            "",
            f"{md_escape(labels.get('project', 'Проект'))}: {md_escape(c.projects[0].text)}",
        ]
    elif c.projects:
        out += ["", f"{md_escape(labels.get('projects', 'Проекты'))}:", ""]
        out += [f"- {md_escape(p.text)}" for p in c.projects]
    if c.achievements:
        out += ["", f"{md_escape(labels.get('achievements', 'Достижения'))}:", ""]
        out += [f"- {md_escape(a.text)}" for a in c.achievements]
    if c.stack:
        stack = ", ".join(md_escape(s) for s in c.stack)
        out += ["", f"**{md_escape(labels.get('stack', 'Стек'))}:** {stack}"]
    return out


def render_markdown(cv: ResolvedCv) -> str:
    labels = cv.labels
    out = [f"# {md_escape(cv.name)}"]
    if cv.title:
        out += ["", md_escape(cv.title)]
    line = [md_escape(cv.location)] if cv.location else []
    line += [_contact(c) for c in cv.contacts]
    if line:
        out += ["", " · ".join(line)]
    if cv.about.strip():
        out += ["", md_escape(cv.about.strip())]

    def section(key: str, default: str, body: list[str]) -> None:
        out.extend(["", f"## {md_escape(labels.get(key, default))}", "", *body])

    if cv.companies:
        body: list[str] = []
        for c in cv.companies:
            body += [*([""] if body else []), *_company(c, labels)]
        section("experience", "Опыт", body)
    if cv.education:
        section(
            "education",
            "Образование",
            [
                "- "
                + " · ".join(
                    md_escape(x) for x in (e.name, e.qualification, e.location, e.dates) if x
                )
                for e in cv.education
            ],
        )
    if groups := [g for g in cv.skills if g.skills]:
        section(
            "skills",
            "Навыки",
            [
                f"- **{md_escape(g.name)}:** {', '.join(md_escape(s) for s in g.skills)}"
                for g in groups
            ],
        )
    if cv.languages:
        section(
            "languages",
            "Языки",
            [
                f"- {md_escape(lg.name)} – {md_escape(lg.level)}"
                if lg.level
                else f"- {md_escape(lg.name)}"
                for lg in cv.languages
            ],
        )
    return "\n".join(out) + "\n"
