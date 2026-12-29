import dayjs from 'dayjs'
import 'dayjs/locale/ru'
import relativeTime from 'dayjs/plugin/relativeTime'

import type { Metadata, Skill } from '../api/types'
import { LANGUAGE_NAMES } from './languages'

dayjs.extend(relativeTime)
dayjs.locale('ru')

export const PLATFORM_LABELS: Record<string, string> = {
  hh: 'hh.ru',
  talanto: 'Talanto',
  hirify: 'Hirify',
  rvc: 'RVC',
  habr: 'Хабр Карьера',
  geekjob: 'GeekJob',
  getmatch: 'getmatch',
  hirehi: 'HireHi',
  telegraph: 'telegra.ph', // spec 005 §3.1: articles a post links to, not a source platform
  telegram: 'Telegram',
  manual: 'Другой источник',
}

export const VALUE_LABELS: Record<string, Record<string, string>> = {
  work_format: { remote: 'Удалённо', office: 'Офис', hybrid: 'Гибрид' },
  employment: { full: 'Полная', part: 'Частичная', project: 'Проект', internship: 'Стажировка' },
  seniority: { intern: 'Intern', junior: 'Junior', middle: 'Middle', senior: 'Senior', lead: 'Lead' },
  salary_period: { month: 'в месяц', year: 'в год', hour: 'в час', unit: 'за единицу работы' },
  language: LANGUAGE_NAMES, // of the text (spec 030)
}

export const RUN_STATUS: Record<string, { label: string; color: string }> = {
  queued: { label: 'в очереди', color: 'gray' },
  running: { label: 'выполняется', color: 'blue' },
  success: { label: 'успешно', color: 'green' },
  partial: { label: 'частично', color: 'yellow' },
  failed: { label: 'ошибка', color: 'red' },
}

export function valueLabel(field: string, value: string): string {
  return VALUE_LABELS[field]?.[value] ?? value
}

/** «1 проект», «3 проекта», «5 проектов»; a fraction takes the «few» form («1,5 года»). */
export function plural(n: number, one: string, few: string, many: string): string {
  const m10 = n % 10, m100 = n % 100
  const form = !Number.isInteger(n) ? few
    : m10 === 1 && m100 !== 11 ? one
    : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few
    : many
  return `${n.toLocaleString('ru-RU')} ${form}`
}

/** The minimal experience badge (spec 013 §4.1.1): «от 1 года», «от 3 лет»; null — none. */
export function experienceLabel(years: unknown): string | null {
  const n = Number(years)
  if (!years || !Number.isFinite(n) || n <= 0) return null
  // «от» takes the genitive: «от 1 года», «от 2 лет», «от 21 года», «от 1,5 года».
  return `от ${Number.isInteger(n) ? plural(n, 'года', 'лет', 'лет') : `${n.toLocaleString('ru-RU')} года`}`
}

const nf = new Intl.NumberFormat('ru-RU')

export function formatSalary(md: Metadata): string | null {
  const from = md.salary_from as number | null | undefined
  const to = md.salary_to as number | null | undefined
  if (from == null && to == null) return null
  const currency = (md.salary_currency as string | undefined) ?? ''
  let amount: string
  if (from != null && to != null && from !== to) amount = `${nf.format(from)} – ${nf.format(to)}`
  else if (from != null && to == null) amount = `от ${nf.format(from)}`
  else if (from == null && to != null) amount = `до ${nf.format(to)}`
  else amount = nf.format(from as number)
  const period = md.salary_period && md.salary_period !== 'month' ? ` ${valueLabel('salary_period', md.salary_period as string)}` : ''
  const gross = md.salary_gross === true ? ' gross' : md.salary_gross === false ? ' net' : ''
  return `${amount} ${currency}${period}${gross}`.trim()
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  return dayjs(value).format('D MMM YYYY, HH:mm')
}

/** A date without the time: «5 нояб. 2026». */
export function formatDay(value: string | null | undefined): string {
  if (!value) return '—'
  return dayjs(value).format('D MMM YYYY')
}

/** Time between two moments: «45 с», «3 мин 12 с», «1 ч 5 мин»; «—» while either is missing. */
export function formatDuration(start: string | null | undefined, end: string | null | undefined): string {
  if (!start || !end) return '—'
  const total = Math.max(0, Math.round(dayjs(end).diff(dayjs(start)) / 1000))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const sec = total % 60
  if (h) return m ? `${h} ч ${m} мин` : `${h} ч`
  if (m) return sec ? `${m} мин ${sec} с` : `${m} мин`
  return `${sec} с`
}

export function fromNow(value: string | null | undefined): string {
  return value ? dayjs(value).fromNow() : '—'
}

export function asList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String)
  if (value === null || value === undefined || value === '') return []
  return [String(value)]
}

function isSkill(value: unknown): value is Skill {
  return typeof value === 'object' && value !== null && 'name' in value
}

/** `Python (от 3 лет)`, `Kafka (необязательно)`. */
export function formatSkill(skill: Skill): string {
  const notes = [
    skill.min_years != null ? `от ${nf.format(skill.min_years)} лет` : null,
    skill.optional ? 'необязательно' : null,
  ].filter(Boolean)
  return notes.length ? `${skill.name} (${notes.join(', ')})` : skill.name
}

export function formatValue(field: string, value: unknown): string {
  if (value === null) return '— (очищено)'
  if (value === undefined) return '—'
  if (typeof value === 'boolean') return value ? 'да' : 'нет'
  if (Array.isArray(value) && value.every(isSkill)) return value.map(formatSkill).join(', ')
  if (Array.isArray(value)) return value.map((v) => valueLabel(field, String(v))).join(', ')
  if (typeof value === 'number') return nf.format(value)
  return valueLabel(field, String(value))
}
