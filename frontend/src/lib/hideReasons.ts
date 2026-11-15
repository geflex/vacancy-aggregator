import type { HideReason, ReturnedChange } from '../api/types'
import { formatSalary, formatValue } from './format'

/** Reasons to hide a position (spec 029 §3.1), as `domain/hide_reasons.REASONS`; `watches` —
 * what the employer would have to change for it to return («Вернётся, если …»), none — never. */
export const HIDE_REASONS: { key: HideReason; label: string; watches: string | null }[] = [
  { key: 'salary', label: 'Зарплата', watches: 'зарплату' },
  { key: 'experience', label: 'Опыт и грейд', watches: 'опыт или грейд' },
  { key: 'english', label: 'Английский', watches: 'английский' },
  { key: 'language', label: 'Язык вакансии', watches: 'язык вакансии' },
  { key: 'location', label: 'Локация и формат', watches: 'локацию или формат' },
  { key: 'employment', label: 'Занятость', watches: 'занятость' },
  { key: 'stack', label: 'Стек', watches: 'стек' },
  { key: 'requirements', label: 'Требования', watches: 'текст вакансии' },
  { key: 'company', label: 'Компания', watches: null },
  { key: 'other', label: 'Другое', watches: null },
]

const LABEL = Object.fromEntries(HIDE_REASONS.map((r) => [r.key, r.label])) as Record<HideReason, string>

export const reasonLabel = (key: HideReason): string => LABEL[key] ?? key

export type ReturnMode = 'off' | 'any' | 'better'
/** `hiding` of settings.yaml (spec 029 §5). */
export type HidingSettings = { return?: ReturnMode; reasons?: Partial<Record<HideReason, ReturnMode>> }

export const modeOf = (hiding: HidingSettings | undefined, key: HideReason): ReturnMode =>
  hiding?.reasons?.[key] ?? hiding?.return ?? 'better'

/** «Вернётся, если работодатель изменит: зарплату, стек» or «Не вернётся сама». */
export function returnPhrase(reasons: HideReason[], hiding: HidingSettings | undefined): string {
  const watched = HIDE_REASONS.filter((r) => r.watches && reasons.includes(r.key) && modeOf(hiding, r.key) !== 'off')
  if (!watched.length) return 'Не вернётся сама'
  const better = watched.some((r) => modeOf(hiding, r.key) === 'better')
  return `Вернётся, если работодатель ${better ? 'улучшит' : 'изменит'}: ${watched.map((r) => r.watches).join(', ')}`
}

const FIELD_LABELS: Record<string, string> = {
  salary: 'Зарплата',
  experience_min: 'Мин. опыт, лет',
  seniority: 'Грейд',
  english_level: 'Английский',
  language: 'Язык вакансии',
  place: 'Локация',
  work_format: 'Формат работы',
  employment: 'Занятость',
  skills: 'Навыки',
  description_text: 'Описание',
}

export const changeLabel = (field: string): string => FIELD_LABELS[field] ?? field

/** A salary of a change is `{from, to, currency, period}` (spec 029 §3.1). */
function salaryText(value: unknown): string {
  if (!value || typeof value !== 'object') return '—'
  const s = value as Record<string, unknown>
  return formatSalary({ salary_from: s.from, salary_to: s.to, salary_currency: s.currency, salary_period: s.period }) ?? '—'
}

export function changeValue(field: string, value: unknown): string {
  if (field === 'salary') return salaryText(value)
  if (value === null || value === undefined) return '—'
  return formatValue(field, value)
}

/** «зарплата: от 400 000 → от 500 000 RUB»; the text — «описание изменено». */
export function changeText(c: ReturnedChange): string {
  const label = changeLabel(c.field).toLowerCase()
  if (c.field === 'description_text') return `${label} изменено`
  const text = `${label}: ${changeValue(c.field, c.old)} → ${changeValue(c.field, c.new)}`
  return c.manual === null || c.manual === undefined ? text : `${text} (вручную: ${changeValue(c.field, c.manual)})`
}
