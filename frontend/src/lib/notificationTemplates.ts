// Ready-made notification templates (spec 039 §5.6, 041 §3): a preset is just a template text.

const DIGEST_HEADER = `{%- if kind == 'digest' -%}
<b>Дайджест вакансий</b>{% if period_start %}: {{ period_start|fmt_dt }} — {{ period_end|fmt_dt }}
{%- endif %}
{%- if not (totals.new or totals.updated or totals.returned or warnings or errors) %}
Никаких изменений.
{%- endif %}
{% endif -%}
`

export const TEMPLATE_PRESETS: { label: string; template: string }[] = [
  {
    label: 'Только новые по наборам',
    template: `${DIGEST_HEADER}{% if totals.new -%}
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
{% endif -%}
{% if totals.auto_linked -%}
🔗 Автоматически слинковано: {{ totals.auto_linked }} (требуют подтверждения)
{% endif -%}
`,
  },
  {
    label: 'Полная сводка',
    template: `${DIGEST_HEADER}{% if totals.new or totals.updated or totals.returned or warnings or errors -%}
<b>Сбор вакансий</b>: новых {{ totals.new }}, обновлено {{ totals.updated }}, вернулось {{ totals.returned }}
{% for r in runs -%}
{{ r.icon }} <b>{{ r.source_name }}</b> — новых {{ r.created }}, обновлено {{ r.updated }}{% if r.error %} — {{ r.error }}{% endif %}
{% endfor -%}
{%- for s in new_sets -%}
{%- if s.items -%}
<b>{{ s.name }}</b> — {{ s.count }}
{% for v in s.items|limit(s.max_items) -%}
• {{ v.line }}
{% endfor -%}
{% endif -%}
{%- endfor -%}
{% if totals.not_in_sets -%}
Не в наборах: {{ totals.not_in_sets }}
{% endif -%}
{% endif -%}
`,
  },
  {
    label: 'Только сбои',
    template: `${DIGEST_HEADER}{% if warnings -%}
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
`,
  },
]
