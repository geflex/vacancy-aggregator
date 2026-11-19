{#
  The built-in Markdown template (spec 010 §4.1). Every {{ expression }} is escaped for Markdown
  (`*`, `_`, `[`… shown literally); `raw` — without escaping (e.g. a macro's output, already
  escaped inside), `mdurl` — a URL for a link.
  The output is tidied: trailing spaces dropped, blank lines collapsed to one — so blocks below
  may leave blank lines freely. Page breaks, alignment and icons are not shown.
#}
{% macro items(list) %}
{% for i in list %}
- {{ i.text }}
{% endfor %}
{% endmacro %}
# {{ cv.name }}

{{ cv.title }}

{% if cv.location %}{{ cv.location }}{% if cv.contacts %} · {% endif %}{% endif %}
{%- for c in cv.contacts %}
{%- if c.url %}[{{ c.label }}]({{ c.url | mdurl }}){% else %}{{ c.label }}{% endif %}
{%- if not loop.last %} · {% endif %}
{%- endfor %}


{% if cv.about %}
{{ cv.about }}
{% endif %}

{% if cv.companies %}
## {{ cv.labels.experience }}

{% for c in cv.companies %}
### {{ c.name }}{% if c.position %} — {{ c.position }}{% endif %}

{% if c.location or c.dates %}
*{{ [c.location, c.dates] | select | join(' · ') }}*
{% endif %}

{% if cv.layout.group_by_project and c.groups %}
{% for g in c.groups %}
{{ cv.labels.project }}: {{ g.project.text }}

{{ items(g.achievements) | raw }}
{% endfor %}
{% if c.ungrouped %}
{{ cv.labels.achievements }}:

{{ items(c.ungrouped) | raw }}
{% endif %}
{% else %}
{% if c.projects | length == 1 %}
{{ cv.labels.project }}: {{ c.projects[0].text }}
{% elif c.projects %}
{{ cv.labels.projects }}:

{{ items(c.projects) | raw }}
{% endif %}

{% if c.achievements %}
{% if c.projects %}{{ cv.labels.achievements }}:

{% endif %}{{ items(c.achievements) | raw }}
{% endif %}
{% endif %}

{% if c.stack %}
**{{ cv.labels.stack }}:** {{ c.stack | join(', ') }}
{% endif %}

{% endfor %}
{% endif %}
{% if cv.education %}
## {{ cv.labels.education }}

{% for e in cv.education %}
- {{ [e.name, e.qualification, e.location, e.dates] | select | join(' · ') }}
{% endfor %}
{% endif %}

{% if cv.skills %}
## {{ cv.labels.skills }}

{% for g in cv.skills %}
- **{{ g.name }}:** {{ g.skills | join(', ') }}
{% endfor %}
{% endif %}

{% if cv.languages %}
## {{ cv.labels.languages }}

{% for l in cv.languages %}
- {{ l.name }}{% if l.level %} – {{ l.level }}{% endif %}
{% endfor %}
{% endif %}
