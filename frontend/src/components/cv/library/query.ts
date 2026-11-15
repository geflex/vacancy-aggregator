import type { CvLibraryItem, CvLibraryKind, CvLibraryQuery } from '../../../api/types'
import { type DocumentSource } from '../CreateDocumentModal'

export const SAVED_QUERY = 'cv-library-query'
export const COLLAPSED = 'cv-library-collapsed'
export const KINDS: { value: CvLibraryKind; label: string }[] = [
  { value: 'variant', label: 'Варианты' },
  { value: 'document', label: 'TeX-документы' },
  { value: 'snapshot', label: 'Снимки' },
  { value: 'file', label: 'Файлы' },
]
export const SORTS = [
  { value: 'updated', label: 'по дате правки' },
  { value: 'applied', label: 'по последнему отклику' },
  { value: 'name', label: 'по названию' },
  { value: 'applications', label: 'по числу откликов' },
]
const LISTS = ['kinds', 'langs', 'levels', 'directions', 'stages', 'outcomes'] as const
/** Keys that only shape the output, not what matches. */
const PRESENTATION = new Set(['view', 'sort', 'order', 'page'])

export function storage<T>(read: () => T, fallback: T): T {
  try {
    return read()
  } catch {
    return fallback
  }
}

export function parseQuery(sp: URLSearchParams): CvLibraryQuery {
  const q: CvLibraryQuery = {}
  for (const key of LISTS) {
    const values = sp.getAll(key)
    if (values.length) (q as Record<string, unknown>)[key] = values
  }
  const str = (key: string) => sp.get(key) || undefined
  q.q = str('q')
  q.base_id = sp.get('base_id') ? Number(sp.get('base_id')) : undefined
  q.applied = sp.get('applied') === 'true' ? true : sp.get('applied') === 'false' ? false : undefined
  q.date_field = (str('date_field') as CvLibraryQuery['date_field']) ?? undefined
  q.date_from = str('date_from')
  q.date_to = str('date_to')
  q.errors = sp.get('errors') === 'true' || undefined
  q.build_errors = sp.get('build_errors') === 'true' || undefined
  q.sort = (str('sort') as CvLibraryQuery['sort']) ?? undefined
  q.order = (str('order') as CvLibraryQuery['order']) ?? undefined
  q.view = (str('view') as CvLibraryQuery['view']) ?? undefined
  q.page = sp.get('page') ? Number(sp.get('page')) : undefined
  return q
}

export function toSearch(q: CvLibraryQuery): URLSearchParams {
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(q)) {
    if (value === undefined || value === null || value === '' || value === false) continue
    if (Array.isArray(value)) value.forEach((v) => sp.append(key, String(v)))
    else sp.append(key, String(value))
  }
  return sp
}

export const hasFilters = (q: CvLibraryQuery) =>
  Object.entries(q).some(([k, v]) => !PRESENTATION.has(k) && v !== undefined && v !== '' && !(Array.isArray(v) && !v.length))

const PATHS: Record<CvLibraryKind, string> = { variant: '/cv', document: '/cv/documents', snapshot: '/cv/snapshots', file: '/cv/files' }
export const itemPath = (item: { kind: CvLibraryKind; id: number }) => `${PATHS[item.kind]}/${item.id}`

/** Rows' actions open the «Править как TeX» dialog through this (spec 020 §3.2). */
export type RowActions = { onCopy: (v: { id: number; name: string }) => void; onTex: (source: DocumentSource) => void }

export const editable = (item: CvLibraryItem) => item.kind === 'variant' || item.kind === 'document'
