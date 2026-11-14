// Stats rows by day, week or month (spec 014 §5).
import dayjs from 'dayjs'

import type { DayStats } from '../api/types'

export type StatsGrouping = 'day' | 'week' | 'month'

export interface StatsRow {
  key: string
  label: string
  /** The row holds today. */
  current: boolean
  /** Set for a one-day row: only those link to the feed filter by day. */
  day?: string
  applications: number
  goal: number | null
  new: number
  hidden: number
  expired: number
  edited: number // positions the employer edited (spec 028 §4.3); a group sums its days
}

function dayRow(d: DayStats, today: string | undefined): StatsRow {
  const current = d.day === today
  return { ...d, key: d.day, label: `${dayjs(d.day).format('dd, D MMM')}${current ? ' (сегодня)' : ''}`, current }
}

function periodLabel(start: dayjs.Dayjs, grouping: 'week' | 'month', current: boolean): string {
  if (grouping === 'month') return `${start.format('MMMM YYYY')}${current ? ' (этот месяц)' : ''}`
  return `${start.format('D MMM')} – ${start.endOf('week').format('D MMM')}${current ? ' (эта неделя)' : ''}`
}

/** `days` — newest first, and so are the rows. */
export function groupStats(days: DayStats[], grouping: StatsGrouping, today: string | undefined): StatsRow[] {
  if (grouping === 'day') return days.map((d) => dayRow(d, today))
  const rows = new Map<string, StatsRow>()
  for (const d of days) {
    const start = dayjs(d.day).startOf(grouping)
    const key = start.format('YYYY-MM-DD')
    const row = rows.get(key) ?? {
      key, label: '', current: false, applications: 0, goal: null, new: 0, hidden: 0, expired: 0, edited: 0,
    }
    row.current ||= d.day === today
    row.label = periodLabel(start, grouping, row.current)
    row.applications += d.applications
    if (d.goal !== null) row.goal = (row.goal ?? 0) + d.goal
    row.new += d.new
    row.hidden += d.hidden
    row.expired += d.expired
    row.edited += d.edited
    rows.set(key, row)
  }
  return [...rows.values()]
}
