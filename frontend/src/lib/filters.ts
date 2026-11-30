import { useCallback, useMemo } from 'react'
import { useSearchParams } from 'react-router'

import type { FeedFilters, TodayStats } from '../api/types'
import { daysAgoPeriod, deadlinePeriodStart, lastDaysAgoPeriod } from './deadline'
import { filterBadges } from './filterBadges'

const LIST_KEYS = ['company', 'contacts', 'place', 'work_format', 'remote_country', 'employment', 'seniority', 'specialization', 'skills', 'tags', 'language', 'stage', 'outcome', 'extra', 'group_source', 'missing', 'strict', 'exclude', 'confirmed', 'hide_reasons'] as const
const NUMBER_LIST_KEYS = ['priority'] as const
const NUMBER_KEYS = ['salary_min', 'salary_max', 'experience_min', 'experience_max', 'match_min', 'match_max', 'rank_by', 'rank_document'] as const
const BOOL_KEYS = ['has_contacts', 'has_application', 'applied_to_company', 'only_overrides', 'edited', 'returned', 'hidden_auto', 'show_archived', 'show_outcome', 'dedup'] as const
const STRING_KEYS = ['q', 'q_in', 'currency', 'english_min', 'published_to', 'sort', 'order', 'expired_on', 'visibility', 'notes', 'contacts_email'] as const
// Filter keys of each field of missing/strict/exclude/confirmed; list fields first.
const FIELD_KEYS: Record<string, (keyof FeedFilters)[]> = {
  company: ['company'], contacts: ['contacts', 'has_contacts', 'contacts_email'], place: ['place'], work_format: ['work_format'], remote_country: ['remote_country'], employment: ['employment'],
  seniority: ['seniority'], specialization: ['specialization'], skills: ['skills'], tags: ['tags'], language: ['language'],
  priority: ['priority'],
  group_source: ['group_source'],
  salary: ['salary_min', 'salary_max'], salary_currency: ['currency'], english_level: ['english_min'],
  experience_min: ['experience_min', 'experience_max'],
}
const SCALAR_FIELDS = new Set(['salary', 'salary_currency', 'english_level', 'experience_min'])
// «Опубликовано с» cleared on purpose: no limit instead of the default period (spec 011 §6.5).
const ANY_TIME = 'all'

function daysParam(params: URLSearchParams, key: string): number | undefined {
  const value = params.get(key)
  return value !== null && /^\d+$/.test(value) ? Number(value) : undefined
}

/**
 * Feed filters live in the URL, so a filtered feed can be bookmarked (spec §8.2).
 * `policy` — gives the default period when the URL has none: the deadline in days back
 * (spec 014 §3.2, 001 §8.2); clearing the field keeps it cleared.
 */
type SetFilters = (next: FeedFilters, options?: { push?: boolean }) => void

export function useFeedFilters(policy?: TodayStats): [FeedFilters, SetFilters, number] {
  const [params, setParams] = useSearchParams()
  const defaultDays = policy?.deadline_days
  const defaultFrom = deadlinePeriodStart(policy)

  const filters = useMemo(() => {
    const f: Record<string, unknown> = {}
    for (const k of LIST_KEYS) if (params.getAll(k).length) f[k] = params.getAll(k)
    // Companies are ids (spec 021 §4.1): a link with a name, made before the registry, is dropped.
    if (f.company) f.company = (f.company as string[]).filter((c) => /^\d+$/.test(c))
    if (!(f.company as string[] | undefined)?.length) delete f.company
    // The raw location is no filter since spec 022 (§4.1): old links and saved filters drop it.
    for (const k of ['missing', 'strict', 'exclude', 'confirmed']) {
      const modes = (f[k] as string[] | undefined)?.filter((x) => x !== 'location')
      if (modes?.length) f[k] = modes
      else delete f[k]
    }
    for (const k of NUMBER_LIST_KEYS) if (params.getAll(k).length) f[k] = params.getAll(k).map(Number)
    for (const k of NUMBER_KEYS) if (params.get(k)) f[k] = Number(params.get(k))
    for (const k of BOOL_KEYS) if (params.get(k)) f[k] = params.get(k) === 'true'
    for (const k of STRING_KEYS) if (params.get(k)) f[k] = params.get(k)
    const from = params.get('published_from')
    const daysFrom = daysParam(params, 'published_days_from')
    const daysTo = daysParam(params, 'published_days_to')
    if (daysFrom !== undefined || daysTo !== undefined) {
      f.published_days_from = daysFrom
      f.published_days_to = daysTo
      delete f.published_to
    } else if (from === ANY_TIME) {
      // Cleared on purpose: no limit instead of the default period.
    } else if (from) {
      f.published_from = from
    } else if (f.published_to) {
      f.published_from = defaultFrom // a link with only «по», made before the relative mode
    }
    // The position's last publication (spec 048 §5): its own keys. A link made before this spec
    // has no such keys and keeps no limit on the last date; a new link without date keys gets
    // the default period on it.
    const lastFrom = params.get('last_published_from')
    const lastTo = params.get('last_published_to')
    const lastDaysFrom = daysParam(params, 'last_published_days_from')
    const lastDaysTo = daysParam(params, 'last_published_days_to')
    const hasFirst = ['published_from', 'published_to', 'published_days_from', 'published_days_to'].some((k) => params.has(k))
    const hasLast = ['last_published_from', 'last_published_to', 'last_published_days_from', 'last_published_days_to'].some((k) => params.has(k))
    if (lastDaysFrom !== undefined || lastDaysTo !== undefined) {
      f.last_published_days_from = lastDaysFrom
      f.last_published_days_to = lastDaysTo
    } else if (lastFrom === ANY_TIME) {
      // Cleared on purpose: no limit on the last date either.
    } else if (lastFrom) {
      f.last_published_from = lastFrom
      if (lastTo) f.last_published_to = lastTo
    } else if (lastTo) {
      f.last_published_to = lastTo
    } else if (!hasFirst && !hasLast) {
      f.last_published_days_from = defaultDays
    }
    // «Показывать скрытые» of old links and saved filters is «Видимость: все» (spec 029 §6.1).
    if (params.get('show_hidden') === 'true' && !f.visibility) f.visibility = 'all'
    const linked = params.get('linked') // true | false | pending (spec 004 §4)
    if (linked) f.linked = linked === 'pending' ? linked : linked === 'true'
    return f as FeedFilters
  }, [params, defaultDays, defaultFrom])

  const setFilters = useCallback(
    (next: FeedFilters, options?: { push?: boolean }) => {
      const search = new URLSearchParams()
      const relative = next.published_days_from !== undefined || next.published_days_to !== undefined
      const lastRelative = next.last_published_days_from !== undefined || next.last_published_days_to !== undefined
      const lastAtDefault = next.last_published_days_from === defaultDays && next.last_published_days_to === undefined
      for (const [k, v] of Object.entries(next)) {
        if (k === 'source_id') continue // part of the path
        // The default period is left out of the URL (spec 048 §5).
        if ((k === 'last_published_days_from' || k === 'last_published_days_to') && lastAtDefault) continue
        // The dates don't apply in the relative mode; an empty «с» is written below.
        if ((k === 'published_from' || k === 'published_to') && relative) continue
        if ((k === 'last_published_from' || k === 'last_published_to') && lastRelative) continue
        if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) continue
        if (Array.isArray(v)) v.forEach((x) => search.append(k, String(x)))
        else search.set(k, String(v))
      }
      // Absent — the default period; `all` — cleared on purpose. The first date's explicit «no
      // limit» also keeps an old link from gaining the last date's default (spec 048 §4.3).
      if (!relative && !next.published_from && !next.published_to && !lastAtDefault && defaultDays !== undefined) search.set('published_from', ANY_TIME)
      if (!lastRelative && !next.last_published_from && !next.last_published_to && !lastAtDefault && defaultDays !== undefined) search.set('last_published_from', ANY_TIME)
      // An explicit action (applying the filters, a search) is a history entry of its own (B76).
      setParams(search, { replace: !options?.push })
    },
    [setParams, defaultDays],
  )

  // The counter on «Фильтры» is the number of badges (spec §8.2, B59).
  const active = useMemo(() => filterBadges(filters).length, [filters])
  return [filters, setFilters, active]
}

/**
 * The filters as the feed is queried: without options that change nothing, so toggling them
 * doesn't refetch it (spec §8.2) — «где искать» without a query; «строго» and «только
 * подтверждённые» without values (or, for a text/range field, with «не задано», which replaces
 * the value); «исключить» without values and «не задано». The URL keeps them all.
 * The relative period becomes dates here (spec 001 §8.2): the API knows only those.
 */
export function feedQuery(f: FeedFilters, policy?: TodayStats): FeedFilters {
  const missing = f.missing ?? []
  const hasValue = (field: string) => (FIELD_KEYS[field] ?? []).some((k) => {
    const v = f[k]
    return Array.isArray(v) ? v.length > 0 : v !== undefined && v !== null && v !== ''
  })
  const keep = (list: string[] | undefined, active: (field: string) => boolean) => {
    const kept = list?.filter(active)
    return kept?.length ? kept : undefined
  }
  const exclude = keep(f.exclude, (x) => hasValue(x) || missing.includes(x))
  // Archived ones and those with an outcome are hidden unless asked for (spec 001 §8.2); a chosen
  // outcome shows its positions by itself.
  const outcomeChosen = !!f.outcome?.some((o) => o !== 'none')
  const {
    q_in,
    published_days_from: daysFrom,
    published_days_to: daysTo,
    last_published_days_from: lastDaysFrom,
    last_published_days_to: lastDaysTo,
    ...rest
  } = f
  const relative = daysFrom !== undefined || daysTo !== undefined
  const lastRelative = lastDaysFrom !== undefined || lastDaysTo !== undefined
  return {
    ...rest,
    ...(relative ? daysAgoPeriod(policy, daysFrom, daysTo) : {}),
    ...(lastRelative ? lastDaysAgoPeriod(policy, lastDaysFrom, lastDaysTo) : {}),
    ...(f.q ? { q_in } : {}),
    show_archived: !!f.show_archived,
    show_outcome: !!f.show_outcome || outcomeChosen,
    strict: keep(f.strict, hasValue),
    exclude,
    confirmed: keep(f.confirmed, (x) => hasValue(x) && !(SCALAR_FIELDS.has(x) && missing.includes(x) && !exclude?.includes(x))),
  }
}
