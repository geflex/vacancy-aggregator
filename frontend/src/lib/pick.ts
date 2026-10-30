/** A property's value from a picked fragment (spec 008 §3) and where a value is in the text (§4). */
import type { FieldType, Mention, Metadata, Skill } from '../api/types'
import { valueLabel } from './format'
import { skillKey } from './skills'
import type { Span } from './textmap'
import { findNumber, findText, normalizeFragment, parseNumber } from './textmap'

export type Picked = { value: unknown } | { error: string }

const ci = (s: string) => s.toLocaleLowerCase()

/** Without repeats, case ignored. */
function appended(current: unknown, items: string[]): string[] {
  const list = Array.isArray(current) ? current.map(String) : []
  const seen = new Set(list.map(ci))
  for (const item of items) {
    if (!seen.has(ci(item))) {
      seen.add(ci(item))
      list.push(item)
    }
  }
  return list
}

/**
 * `extracted` — the extractor on the fragment: its value of the field comes first, then the
 * type's own parsing; lists get the found values appended.
 */
export function pickValue(type: FieldType, field: string, fragment: string, extracted: Metadata, current: unknown, options: string[]): Picked {
  const text = normalizeFragment(fragment)
  const found = extracted[field]
  const option = () => options.find((o) => ci(o) === ci(text) || ci(valueLabel(field, o)) === ci(text))
  switch (type) {
    case 'number': {
      const n = typeof found === 'number' ? found : parseNumber(text)
      return n === null ? { error: 'число не найдено' } : { value: n }
    }
    case 'enum': {
      const v = typeof found === 'string' ? found : option()
      return v ? { value: v } : { error: `не распознано: ${text}` }
    }
    case 'enum_list': {
      const items = Array.isArray(found) && found.length ? found.map(String) : [option()].filter((x) => x !== undefined)
      return items.length ? { value: appended(current, items) } : { error: `не распознано: ${text}` }
    }
    case 'string_list': {
      const items = Array.isArray(found) && found.length ? found.map(String) : [text]
      return { value: appended(current, items) }
    }
    case 'bool':
      return typeof found === 'boolean' ? { value: found } : { error: `не распознано: ${text}` }
    default:
      return { value: text }
  }
}

const isSkill = (v: unknown): v is Skill => typeof v === 'object' && v !== null && 'name' in v

function unique(spans: Span[]): Span[] {
  const seen = new Set<string>()
  return spans
    .filter((s) => !seen.has(s.join()) && seen.add(s.join()))
    .sort((a, b) => a[0] - b[0])
}

/** Mentions of a skill by the registry, else its name as a word. */
export function skillSpans(name: string, text: string, mentions: Mention[]): Span[] {
  const found = mentions.filter((m) => m.field === 'skills' && skillKey(m.value) === skillKey(name)).map((m): Span => [m.start, m.end])
  return found.length ? found : findText(text, name)
}

/** Where the value is in the text: each list item separately, enums by the extractor's mentions too. */
export function valueSpans(field: string, value: unknown, text: string, mentions: Mention[]): Span[] {
  if (value === null || value === undefined || value === '' || !text) return []
  const items = Array.isArray(value) ? value : [value]
  const spans: Span[] = []
  for (const item of items) {
    if (isSkill(item)) {
      if (item.name.trim()) spans.push(...skillSpans(item.name, text, mentions))
    } else if (typeof item === 'number') {
      spans.push(...findNumber(text, item))
    } else if (typeof item === 'string' && item.trim()) {
      spans.push(...mentions.filter((m) => m.field === field && m.value === item).map((m): Span => [m.start, m.end]))
      spans.push(...findText(text, item))
      const label = valueLabel(field, item)
      if (label !== item) spans.push(...findText(text, label))
    }
  }
  return unique(spans)
}
