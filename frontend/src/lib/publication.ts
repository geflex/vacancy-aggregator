// Publication dates of the position (spec 048 §6): a relative range and its hints.
import dayjs from 'dayjs'

import type { PublicationRef, TodayStats } from '../api/types'
import { localDay } from './deadline'
import { plural } from './format'

/** «сегодня», «вчера», «N дней назад» by calendar days in the settings' zone. */
export function relativeDay(at: string, policy?: TodayStats): string {
  const today = policy?.day ?? dayjs().format('YYYY-MM-DD')
  const day = policy ? localDay(at, policy.timezone) : dayjs(at).format('YYYY-MM-DD')
  const days = dayjs(today).diff(dayjs(day), 'day')
  if (days <= 0) return 'сегодня'
  if (days === 1) return 'вчера'
  return `${plural(days, 'день', 'дня', 'дней')} назад`
}

/** «22 дня назад – сегодня»; one date when both give the same text (spec 048 §6.1). */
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
