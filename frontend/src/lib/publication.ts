// Publication dates of the position (spec 048 §6): a relative range and its hints.
import dayjs from 'dayjs'

import type { PublicationRef, TodayStats } from '../api/types'
import { localDay } from './deadline'
import { plural } from './format'

const HOUR_MS = 60 * 60 * 1000
const DAY_MS = 24 * HOUR_MS

/** «3 часа назад», «минуту назад» within a day (as before spec 048), else «вчера»/«N дней назад»
 * by calendar days in the settings' zone. */
export function relativeDay(at: string, policy?: TodayStats): string {
  const elapsed = dayjs().valueOf() - dayjs(at).valueOf()
  if (elapsed >= 0 && elapsed < DAY_MS) {
    const minutes = Math.max(1, Math.round(elapsed / 60_000))
    if (minutes < 60) return `${plural(minutes, 'минуту', 'минуты', 'минут')} назад`
    return `${plural(Math.round(minutes / 60), 'час', 'часа', 'часов')} назад`
  }
  const today = policy?.day ?? dayjs().format('YYYY-MM-DD')
  const day = policy ? localDay(at, policy.timezone) : dayjs(at).format('YYYY-MM-DD')
  const days = dayjs(today).diff(dayjs(day), 'day')
  if (days <= 0) return 'сегодня'
  if (days === 1) return 'вчера'
  return `${plural(days, 'день', 'дня', 'дней')} назад`
}

/** «22 дня назад – 3 часа назад»; one date when both give the same text (spec 048 §6.1). */
export function publicationRange(first: string, last: string, policy?: TodayStats): string {
  const from = relativeDay(first, policy)
  const to = relativeDay(last, policy)
  return from === to ? from : `${from} – ${to}`
}

/** `03.11.2026, 11:17` — the dates in the tooltips (spec 048 §6.1). */
export function formatMoment(value: string | null | undefined): string {
  return value ? dayjs(value).format('DD.MM.YYYY, HH:mm') : '—'
}

/** The two lines of the hover hint, each date with its source (spec 048 §6.1). */
export function publicationHint(first: PublicationRef, last: PublicationRef): string {
  return [
    `Первая публикация (${first.source_name}): ${formatMoment(first.at)}`,
    `Последняя публикация (${last.source_name}): ${formatMoment(last.at)}`,
  ].join('\n')
}
