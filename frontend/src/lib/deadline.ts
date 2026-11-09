// The apply deadline of a vacancy (spec 014 §3): days are calendar days in the settings' zone.
import dayjs from 'dayjs'
import timezone from 'dayjs/plugin/timezone'
import utc from 'dayjs/plugin/utc'

import type { TodayStats, VacancyItem } from '../api/types'
import { plural } from './format'

dayjs.extend(utc)
dayjs.extend(timezone)

export type DeadlineStatus = 'ok' | 'warn' | 'today' | 'overdue'

export interface Deadline {
  last: string // YYYY-MM-DD, the last day to apply
  left: number // days left; 0 — today, negative — overdue
  status: DeadlineStatus
}

/** `YYYY-MM-DD` of a moment in the zone. */
export function localDay(moment: string | Date, zone: string): string {
  return dayjs(moment).tz(zone).format('YYYY-MM-DD')
}

/** No deadline once the position has an application or is hidden. */
export function deadlineOf(
  v: Pick<VacancyItem, 'published_at' | 'first_seen_at' | 'hidden' | 'stage'>,
  policy: TodayStats | undefined,
): Deadline | null {
  if (!policy || v.stage !== null || v.hidden) return null
  const published = localDay(v.published_at ?? v.first_seen_at, policy.timezone)
  const last = dayjs(published).add(policy.deadline_days, 'day')
  const left = last.diff(dayjs(policy.day), 'day')
  const status = left < 0 ? 'overdue' : left === 0 ? 'today' : left <= policy.deadline_warn_days ? 'warn' : 'ok'
  return { last: last.format('YYYY-MM-DD'), left, status }
}

export const DEADLINE_COLORS: Record<DeadlineStatus, string> = { ok: 'gray', warn: 'yellow', today: 'orange', overdue: 'red' }

/** «Опубликовано с» by default: the start of (today − deadline_days) in the zone (spec 014 §3.2). */
export function deadlinePeriodStart(policy: TodayStats | undefined): string | undefined {
  if (!policy) return undefined
  return dayjs.tz(policy.day, policy.timezone).subtract(policy.deadline_days, 'day').startOf('day').toISOString()
}

/** The dates of the relative «Опубликовано» (spec 001 §8.2): from the start of one day to the end of another. */
export function daysAgoPeriod(policy: TodayStats | undefined, from?: number, to?: number): { published_from?: string; published_to?: string } {
  if (!policy) return {}
  const ago = (n: number) => dayjs.tz(policy.day, policy.timezone).subtract(n, 'day')
  return {
    published_from: from === undefined ? undefined : ago(from).startOf('day').toISOString(),
    published_to: to === undefined ? undefined : ago(to).endOf('day').toISOString(),
  }
}

/** The colour of the progress against the daily goal (spec 014 §4). */
export function goalColor(applications: number, goal: number): string {
  const share = applications / goal
  return share < 0.5 ? 'red' : share < 1 ? 'yellow' : 'green'
}

/** The same colour as a CSS value, for text next to the bar: `c="yellow"` alone is a different shade. */
export function goalColorVar(applications: number, goal: number): string {
  return `var(--mantine-color-${goalColor(applications, goal)}-filled)`
}

/** The feed's badge (spec 014 §3.1); none while the deadline is far. */
export function deadlineBadge(d: Deadline): string | null {
  if (d.status === 'overdue') return 'просрочена'
  if (d.status === 'today') return 'сегодня последний день'
  if (d.status === 'warn') return `ещё ${plural(d.left, 'день', 'дня', 'дней')}`
  return null
}

/** «6 нояб (ещё 2 дня)» for the vacancy's card. */
export function deadlineText(d: Deadline): string {
  const when = d.left < 0 ? `просрочена ${plural(-d.left, 'день', 'дня', 'дней')} назад`
    : d.left === 0 ? 'сегодня' : `ещё ${plural(d.left, 'день', 'дня', 'дней')}`
  return `${dayjs(d.last).format('D MMM')} (${when})`
}

