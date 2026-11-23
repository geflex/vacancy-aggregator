"""The notification message template (spec 039 §5).

Jinja in the sandboxed environment with HTML autoescaping; the default template is compact and
lives here, in the config layer, so both the settings model (validation) and `notify` (rendering)
can use it without breaking the import order (spec 027).
"""

from __future__ import annotations

import html as html_module
import re
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

DEFAULT_TEMPLATE = """\
{%- if kind == 'digest' -%}
<b>Дайджест вакансий</b>{% if period_start %}: {{ period_start|fmt_dt }} — {{ period_end|fmt_dt }}
{%- endif %}
{%- if not (totals.new or totals.updated or totals.returned or warnings or errors) %}
Никаких изменений.
{%- endif %}
{% endif -%}
{%- if totals.new or totals.updated or totals.returned or warnings or errors -%}
{%- for s in new_sets -%}
{%- if s.items -%}
<b>{{ s.name }}</b> — {{ s.count }}
{% for v in s.items|limit(s.max_items) -%}
• {{ v.line }}
{% endfor -%}
{%- if s.available > s.max_items -%}
… и ещё {{ s.available - s.max_items }}
{% endif -%}
{% endif -%}
{%- endfor -%}
{% if totals.updated or totals.returned -%}
{% if totals.updated %}↻ Обновлено: {{ totals.updated }}{% endif %}
{%- if totals.returned %}
↩️ Вернулись после скрытия: {{ totals.returned }}
{% endif -%}
{% endif -%}
{% if totals.auto_linked -%}
🔗 Автоматически слинковано: {{ totals.auto_linked }} (требуют подтверждения)
{% endif -%}
{% if totals.not_in_sets -%}
Не в наборах: {{ totals.not_in_sets }}
{% endif -%}
{% if warnings -%}
<b>Предупреждения</b>
{% for r in warnings -%}
{{ r.icon }} <b>{{ r.source_name }}</b>{% if r.error %} — {{ r.error }}{% endif %}
{% endfor -%}
{% endif -%}
{% if errors -%}
<b>Ошибки</b>
{% for r in errors -%}
{{ r.icon }} <b>{{ r.source_name }}</b>{% if r.error %} — {{ r.error }}{% endif %}
{% endfor -%}
{% endif -%}
{% endif -%}
"""

_TAG_RE = re.compile(r"<[^>]*>")


def _fmt_dt(value: datetime | None, fmt: str = "%d.%m.%Y %H:%M") -> str:
    return value.strftime(fmt) if value is not None else ""


def _sort_by(items: Iterable[Any], field: str, reverse: bool = False) -> list[Any]:
    """By the field, `None` last either way (spec 039 §5.3)."""
    present = [item for item in items if getattr(item, field) is not None]
    missing = [item for item in items if getattr(item, field) is None]
    present.sort(key=lambda item: getattr(item, field), reverse=reverse)
    return [*present, *missing]


def _limit(items: Sequence[Any], count: int) -> list[Any]:
    return list(items[: max(int(count), 0)])


def make_environment() -> SandboxedEnvironment:
    env = SandboxedEnvironment(autoescape=True, undefined=StrictUndefined)
    env.filters["fmt_dt"] = _fmt_dt
    env.filters["sort_by"] = _sort_by
    env.filters["limit"] = _limit
    return env


def validate_template(template: str) -> str:
    """The Jinja syntax only (spec 039 §3.1); an empty template is valid and sends nothing."""
    try:
        make_environment().parse(template)
    except Exception as exc:  # jinja2.TemplateSyntaxError and nested errors
        raise ValueError(f"invalid notification template: {exc}") from exc
    return template


def visible_text(text: str) -> str:
    """The rendered text without HTML tags, entities and whitespace (spec 039 §5.5)."""
    return html_module.unescape(_TAG_RE.sub("", text)).strip()
