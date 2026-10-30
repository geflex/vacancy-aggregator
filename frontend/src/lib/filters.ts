import dayjs from 'dayjs'
import { useCallback, useMemo } from 'react'
import { useSearchParams } from 'react-router'

import type { FeedFilters } from '../api/types'

const LIST_KEYS = ['company', 'location', 'work_format', 'employment', 'seniority', 'specialization', 'skills', 'tags', 'stage', 'outcome', 'extra', 'missing', 'strict', 'exclude', 'confirmed'] as const
const NUMBER_LIST_KEYS = ['priority'] as const
const NUMBER_KEYS = ['salary_min', 'salary_max', 'experience_min', 'experience_max', 'rank_by'] as const
const BOOL_KEYS = ['has_contacts', 'has_application', 'only_overrides', 'show_hidden', 'show_archived', 'dedup'] as const
const STRING_KEYS = ['q', 'currency', 'english_min', 'published_to', 'sort'] as const
// «Опубликовано с» cleared on purpose: no limit instead of the default period (spec 011 §6.5).
const ANY_TIME = 'all'

const UNITS: Record<string, dayjs.ManipulateType> = { s: 'second', m: 'minute', h: 'hour', d: 'day', w: 'week' }

/** The start of the collection period `max_age` (`7d`, `2w`, …) back from today. */
export function periodStart(maxAge: string | undefined): string | undefined {
  const match = maxAge?.trim().match(/^(\d+)\s*([smhdw])$/)
  if (!match) return undefined
  return dayjs().subtract(Number(match[1]), UNITS[match[2]]).startOf('day').toISOString()
}

/**
 * Feed filters live in the URL, so a filtered feed can be bookmarked (spec §8.2).
 * `defaultFrom` — «Опубликовано с» when the URL has none (spec 011 §6.5); clearing the field
 * keeps it cleared.
 */
export function useFeedFilters(defaultFrom?: string): [FeedFilters, (next: FeedFilters) => void, number] {
  const [params, setParams] = useSearchParams()

  const filters = useMemo(() => {
    const f: Record<string, unknown> = {}
    for (const k of LIST_KEYS) if (params.getAll(k).length) f[k] = params.getAll(k)
    for (const k of NUMBER_LIST_KEYS) if (params.getAll(k).length) f[k] = params.getAll(k).map(Number)
    for (const k of NUMBER_KEYS) if (params.get(k)) f[k] = Number(params.get(k))
    for (const k of BOOL_KEYS) if (params.get(k)) f[k] = params.get(k) === 'true'
    for (const k of STRING_KEYS) if (params.get(k)) f[k] = params.get(k)
    const from = params.get('published_from')
    // The key stays even when cleared, so spreading the filters keeps it cleared.
    f.published_from = from === ANY_TIME ? undefined : from || defaultFrom
    const linked = params.get('linked') // true | false | pending (spec 004 §4)
    if (linked) f.linked = linked === 'pending' ? linked : linked === 'true'
    return f as FeedFilters
  }, [params, defaultFrom])

  const setFilters = useCallback(
    (next: FeedFilters) => {
      const search = new URLSearchParams()
      for (const [k, v] of Object.entries(next)) {
        if (k === 'source_id') continue // part of the path
        if (k === 'published_from') {
          // Absent — the default period; present but empty — cleared on purpose.
          if (!v && defaultFrom) search.set(k, ANY_TIME)
          else if (v && v !== defaultFrom) search.set(k, String(v))
          continue
        }
        if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) continue
        if (Array.isArray(v)) v.forEach((x) => search.append(k, String(x)))
        else search.set(k, String(v))
      }
      setParams(search, { replace: true })
    },
    [setParams, defaultFrom],
  )

  // «строго», «исключить» and «только подтверждённые» only modify a filter, so they do not count on
  // their own; neither does the default period.
  const active = Object.entries(filters).filter(
    ([k, v]) =>
      !['sort', 'q', 'strict', 'exclude', 'confirmed', 'rank_by', 'published_from'].includes(k) ||
      (k === 'published_from' && params.has(k) && v !== defaultFrom),
  ).length
  return [filters, setFilters, active]
}
