import { useCallback, useMemo } from 'react'
import { useSearchParams } from 'react-router'

import type { FeedFilters } from '../api/types'
import { filterBadges } from './filterBadges'

const LIST_KEYS = ['company', 'place', 'work_format', 'employment', 'seniority', 'specialization', 'skills', 'tags', 'stage', 'outcome', 'extra', 'missing', 'strict', 'exclude', 'confirmed'] as const
const NUMBER_LIST_KEYS = ['priority'] as const
const NUMBER_KEYS = ['salary_min', 'salary_max', 'experience_min', 'experience_max', 'rank_by', 'rank_document'] as const
const BOOL_KEYS = ['has_contacts', 'has_application', 'applied_to_company', 'only_overrides', 'show_hidden', 'show_archived', 'dedup'] as const
const STRING_KEYS = ['q', 'q_in', 'currency', 'english_min', 'published_to', 'sort', 'order', 'expired_on'] as const
// «Опубликовано с» cleared on purpose: no limit instead of the default period (spec 011 §6.5).
const ANY_TIME = 'all'


/**
 * Feed filters live in the URL, so a filtered feed can be bookmarked (spec §8.2).
 * `defaultFrom` — «Опубликовано с» when the URL has none (spec 011 §6.5, 014 §3.2); clearing the field
 * keeps it cleared.
 */
export function useFeedFilters(defaultFrom?: string): [FeedFilters, (next: FeedFilters) => void, number] {
  const [params, setParams] = useSearchParams()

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

  // The counter on «Фильтры» is the number of badges (spec §8.2, B59).
  const active = useMemo(() => filterBadges(filters, defaultFrom).length, [filters, defaultFrom])
  return [filters, setFilters, active]
}
