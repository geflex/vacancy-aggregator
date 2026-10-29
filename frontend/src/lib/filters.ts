import { useCallback, useMemo } from 'react'
import { useSearchParams } from 'react-router'

import type { FeedFilters } from '../api/types'

const LIST_KEYS = ['company', 'location', 'work_format', 'employment', 'seniority', 'specialization', 'skills', 'tags', 'stage', 'outcome', 'extra', 'missing', 'strict', 'exclude', 'confirmed'] as const
const NUMBER_LIST_KEYS = ['priority'] as const
const NUMBER_KEYS = ['salary_min', 'salary_max', 'experience_min', 'experience_max'] as const
const BOOL_KEYS = ['has_contacts', 'has_application', 'only_overrides', 'show_hidden', 'show_archived', 'dedup'] as const
const STRING_KEYS = ['q', 'currency', 'english_min', 'published_from', 'published_to', 'sort'] as const

/** Feed filters live in the URL, so a filtered feed can be bookmarked (spec §8.2). */
export function useFeedFilters(): [FeedFilters, (next: FeedFilters) => void, number] {
  const [params, setParams] = useSearchParams()

  const filters = useMemo(() => {
    const f: Record<string, unknown> = {}
    for (const k of LIST_KEYS) if (params.getAll(k).length) f[k] = params.getAll(k)
    for (const k of NUMBER_LIST_KEYS) if (params.getAll(k).length) f[k] = params.getAll(k).map(Number)
    for (const k of NUMBER_KEYS) if (params.get(k)) f[k] = Number(params.get(k))
    for (const k of BOOL_KEYS) if (params.get(k)) f[k] = params.get(k) === 'true'
    for (const k of STRING_KEYS) if (params.get(k)) f[k] = params.get(k)
    const linked = params.get('linked') // true | false | pending (spec 004 §4)
    if (linked) f.linked = linked === 'pending' ? linked : linked === 'true'
    return f as FeedFilters
  }, [params])

  const setFilters = useCallback(
    (next: FeedFilters) => {
      const search = new URLSearchParams()
      for (const [k, v] of Object.entries(next)) {
        if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) continue
        if (k === 'source_id') continue // part of the path
        if (Array.isArray(v)) v.forEach((x) => search.append(k, String(x)))
        else search.set(k, String(v))
      }
      setParams(search, { replace: true })
    },
    [setParams],
  )

  // «строго», «исключить» and «только подтверждённые» only modify a filter, so they do not count on their own.
  const active = Object.keys(filters).filter((k) => !['sort', 'q', 'strict', 'exclude', 'confirmed'].includes(k)).length
  return [filters, setFilters, active]
}
