// Badges of the active feed filters (spec 001 §8.2, B59). The «Фильтры» counter is their number.

import type { FeedFilters } from '../api/types'
import { VALUE_LABELS } from './format'
import { reasonLabel } from './hideReasons'

export interface FilterBadge {
  /** A panel field: lights it up in the open panel. */
  field: string
  label: string
  /** The filters without this one (values, «не задано» and the modes of the field). */
  clear: (filters: FeedFilters) => FeedFilters
}

export interface BadgeLabels {
  priority: (v: number) => string
  stage: (v: string) => string
  outcome: (v: string) => string
  /** The company filter holds ids of the registry (spec 021 §4.1). */
  company?: (id: string) => string
  /** The position's sources are ids of `sources` (spec §8.2, #229). */
  source?: (id: string) => string
}

const PLAIN: BadgeLabels = { priority: String, stage: String, outcome: String }

// List filters: [filter key, label, field in missing/strict/exclude/confirmed].
const LISTS: [keyof FeedFilters, string, string][] = [
  ['company', 'Компания', 'company'],
  ['place', 'Локация', 'place'],
  ['work_format', 'Формат', 'work_format'],
  ['remote_country', 'Страна удалёнки', 'remote_country'],
  ['seniority', 'Грейд', 'seniority'],
  ['employment', 'Занятость', 'employment'],
  ['specialization', 'Специализация', 'specialization'],
  ['skills', 'Навыки', 'skills'],
  ['tags', 'Теги', 'tags'],
  ['language', 'Язык вакансии', 'language'], // spec 030 §6.2
  ['priority', 'Приоритет', 'priority'],
  ['group_source', 'Источник позиции', 'group_source'], // spec §8.2, #229
]

const SEGMENTS: [keyof FeedFilters, string, Record<string, string>][] = [
  ['has_application', 'Отклик', { true: 'есть', false: 'нет' }],
  ['applied_to_company', 'Откликался в компанию', { true: 'да', false: 'нет' }],
  ['linked', 'Слинкована', { true: 'да', false: 'нет', pending: 'подтвердить' }],
]

const num = (v: number) => v.toLocaleString('ru-RU')
const day = (v: string) => new Date(v).toLocaleDateString('ru-RU')

function range(from?: string, to?: string): string {
  if (from && to) return `${from} – ${to}`
  return from ? `от ${from}` : `до ${to}`
}

/** Remove `field` from the mode lists; `keys` set to undefined. */
function without(field: string, keys: (keyof FeedFilters)[]) {
  return (f: FeedFilters): FeedFilters => {
    const next: FeedFilters = { ...f }
    for (const k of keys) (next as Record<string, unknown>)[k] = undefined
    for (const mode of ['missing', 'strict', 'exclude', 'confirmed'] as const) {
      const list = f[mode]?.filter((x) => x !== field)
      next[mode] = list?.length ? list : undefined
    }
    return next
  }
}

/** The relative «Опубликовано» (spec 001 §8.2). */
function daysAgo(from?: number, to?: number): string {
  if (to === undefined) return `за ${from} дн.`
  if (from === undefined) return `до ${to} дн. назад`
  return from === to ? `${from} дн. назад` : `${from}–${to} дн. назад`
}

/**
 * The badges of the active filters. The feed's default period is on the last publication
 * (spec 048 §5): it is a badge like any other, its cross clears it.
 */
export function filterBadges(f: FeedFilters, labels: BadgeLabels = PLAIN): FilterBadge[] {
  const badges: FilterBadge[] = []
  const missing = new Set(f.missing ?? [])
  const modes = (field: string, withConfirmed = true) => {
    const extra = [f.strict?.includes(field) && 'строго', withConfirmed && f.confirmed?.includes(field) && 'подтверждённые']
      .filter(Boolean)
      .join(', ')
    return `${f.exclude?.includes(field) ? ' — кроме' : ''}${extra ? ` (${extra})` : ''}`
  }

  for (const [key, label, field] of LISTS) {
    const values = ((f[key] as (string | number)[] | undefined) ?? []).map((v) =>
      key === 'priority'
        ? labels.priority(Number(v))
        : key === 'company' && labels.company
          ? labels.company(String(v))
          : key === 'group_source' && labels.source
            ? labels.source(String(v))
            : (VALUE_LABELS[field]?.[String(v)] ?? String(v)),
    )
    if (missing.has(field)) values.unshift('не задано')
    if (!values.length) continue
    badges.push({ field, label: `${label}${modes(field, key !== 'priority')}: ${values.join(', ')}`, clear: without(field, [key]) })
  }

  // Text and range filters: «не задано» replaces the value.
  const scalar = (field: string, label: string, keys: (keyof FeedFilters)[], value: string | undefined) => {
    const text = missing.has(field) ? 'не задано' : value
    if (text) badges.push({ field, label: `${label}${modes(field)}: ${text}`, clear: without(field, keys) })
  }
  const matchRange = f.match_min !== undefined || f.match_max !== undefined
  scalar('match', 'Совпадение', ['match_min', 'match_max'],
    matchRange ? range(f.match_min === undefined ? undefined : `${f.match_min}%`, f.match_max === undefined ? undefined : `${f.match_max}%`) : undefined)
  const salary = f.salary_min !== undefined || f.salary_max !== undefined
  scalar('salary', 'Зарплата', ['salary_min', 'salary_max'],
    salary ? range(f.salary_min === undefined ? undefined : num(f.salary_min), f.salary_max === undefined ? undefined : num(f.salary_max)) : undefined)
  scalar('salary_currency', 'Валюта', ['currency'], f.currency)
  scalar('english_level', 'Английский', ['english_min'], f.english_min && `от ${f.english_min}`)
  const experience = f.experience_min !== undefined || f.experience_max !== undefined
  scalar('experience_min', 'Опыт, лет', ['experience_min', 'experience_max'],
    experience ? range(f.experience_min?.toString(), f.experience_max?.toString()) : undefined)

  const from = f.published_from ? day(f.published_from) : undefined
  const to = f.published_to ? day(f.published_to) : undefined
  const daysFrom = f.published_days_from
  const daysTo = f.published_days_to
  const relative = daysFrom !== undefined || daysTo !== undefined
  const first = missing.has('published_at')
    ? 'не задано'
    : relative ? daysAgo(daysFrom, daysTo) : from && to ? `${from} – ${to}` : from ? `с ${from}` : to ? `по ${to}` : undefined
  if (first) {
    badges.push({
      field: 'published_at',
      label: `Первая публикация: ${first}`,
      clear: without('published_at', ['published_from', 'published_to', 'published_days_from', 'published_days_to']),
    })
  }

  // The default period is on the last publication (spec 048 §5): its badge is a badge like any
  // other, the cross clears the limit (the URL keeps `last_published_from=all`). A link made
  // before this spec has no last-date keys and shows no badge for it (§4.3).
  const lastFrom = f.last_published_from ? day(f.last_published_from) : undefined
  const lastTo = f.last_published_to ? day(f.last_published_to) : undefined
  const lastDaysFrom = f.last_published_days_from
  const lastDaysTo = f.last_published_days_to
  const lastRelative = lastDaysFrom !== undefined || lastDaysTo !== undefined
  const last = missing.has('last_published_at')
    ? 'не задано'
    : lastRelative ? daysAgo(lastDaysFrom, lastDaysTo) : lastFrom && lastTo ? `${lastFrom} – ${lastTo}` : lastFrom ? `с ${lastFrom}` : lastTo ? `по ${lastTo}` : undefined
  if (last) {
    badges.push({
      field: 'last_published_at',
      label: `Последняя публикация: ${last}`,
      clear: without('last_published_at', ['last_published_from', 'last_published_to', 'last_published_days_from', 'last_published_days_to']),
    })
  }

  if (f.extra?.length) badges.push({ field: 'extra', label: `Доп. поля: ${f.extra.join(', ')}`, clear: (x) => ({ ...x, extra: undefined }) })
  // Contacts: values and the modes «есть», «нет», «почта», «только почта» (spec §8.2, #188).
  const contacts = [
    f.has_contacts === true ? 'есть' : f.has_contacts === false ? 'нет' : undefined,
    f.contacts_email === 'only' ? 'только почта'
      : f.contacts_email === 'other' ? 'есть, кроме почты'
        : f.contacts_email === 'any' ? 'почта' : undefined,
    ...(f.contacts ?? []),
  ].filter((v): v is string => !!v)
  if (contacts.length) {
    badges.push({
      field: 'contacts',
      label: `Контакты${modes('contacts', false)}: ${contacts.join(', ')}`,
      clear: without('contacts', ['contacts', 'has_contacts', 'contacts_email']),
    })
  }
  for (const [key, label, values] of SEGMENTS) {
    const v = f[key]
    if (v !== undefined) badges.push({ field: key, label: `${label}: ${values[String(v)] ?? String(v)}`, clear: (x) => ({ ...x, [key]: undefined }) })
  }
  if (f.expired_on) badges.push({ field: 'expired_on', label: `Истекли в день: ${day(f.expired_on)}`, clear: (x) => ({ ...x, expired_on: undefined }) })
  if (f.stage?.length) badges.push({ field: 'stage', label: `Этап: ${f.stage.map(labels.stage).join(', ')}`, clear: (x) => ({ ...x, stage: undefined }) })
  if (f.outcome?.length) {
    const names = f.outcome.map((v) => (v === 'none' ? 'итога нет' : labels.outcome(v)))
    badges.push({ field: 'outcome', label: `Итог: ${names.join(', ')}`, clear: (x) => ({ ...x, outcome: undefined }) })
  }
  const flag = (key: keyof FeedFilters, on: boolean, label: string) => {
    if (on) badges.push({ field: key, label, clear: (x) => ({ ...x, [key]: undefined }) })
  }
  flag('only_overrides', !!f.only_overrides, 'Только с ручными правками')
  flag('edited', !!f.edited, 'Редактировалась работодателем')
  // Spec 029 §6.
  if (f.visibility) flag('visibility', true, f.visibility === 'hidden' ? 'Скрытые' : 'Видимые и скрытые')
  flag('returned', !!f.returned, 'Вернулись')
  flag('hidden_auto', !!f.hidden_auto, 'Скрыты автоматически') // spec 030 §7
  if (f.notes) flag('notes', true, f.notes === 'has' ? 'С заметками' : 'Без заметок')
  if (f.hide_reasons?.length) {
    badges.push({ field: 'hide_reasons', label: `Причины скрытия: ${f.hide_reasons.map(reasonLabel).join(', ')}`, clear: (x) => ({ ...x, hide_reasons: undefined }) })
  }
  flag('show_archived', !!f.show_archived, 'Показаны архивные') // hidden by default (spec 001 §8.2)
  flag('show_outcome', !!f.show_outcome, 'Показаны с итогом')
  flag('dedup', f.dedup === false, 'Без дедупликации')
  return badges
}
