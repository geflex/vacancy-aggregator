// Apply deadline, daily goal, stats (spec 014).

export interface TodayStats {
  day: string
  applications: number
  goal: number | null // null: no goal
  expiring: number // positions whose last day is today, without an application yet
  deadline_days: number
  deadline_warn_days: number
  timezone: string
}

export interface DayStats {
  day: string
  new: number
  applications: number
  goal: number | null
  hidden: number
  expired: number
  edited: number // positions the employer edited that day (spec 028 §4.3)
}
