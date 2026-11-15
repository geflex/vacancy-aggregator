import type { CvOverrides, CvText } from '../api/types'

export const LANGS = [
  { value: 'ru', label: 'RU' },
  { value: 'en', label: 'EN' },
]

/** A stable id for a new profile element: variants refer to it. */
export const newId = () => Math.random().toString(36).slice(2, 10)

export const textOf = (t: CvText | null | undefined, lang: 'ru' | 'en' = 'ru') => (t?.[lang] ?? '').trim()
export const isEmptyText = (t: CvText | null | undefined) => !textOf(t, 'ru') && !textOf(t, 'en')

export function moved<T>(list: T[], from: number, to: number): T[] {
  const out = [...list]
  const [item] = out.splice(from, 1)
  out.splice(to, 0, item)
  return out
}

type Json = Record<string, unknown>
const isObject = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v)

/** One choice under two keys (spec 031 §4.2–§4.3): a later document setting one takes the other
 * back, so the nearest choice wins (as `cv.model.merge`). */
const EXCLUSIVE: Record<string, string> = { text: 'wording', wording: 'text', position: 'position_text', position_text: 'position' }

/** Deep merge, later wins; lists and scalars are replaced (as `cv.model.merge`). */
export function merge<T extends object>(...docs: T[]): T {
  const out: Json = {}
  for (const doc of docs) {
    for (const [k, v] of Object.entries(doc)) {
      out[k] = isObject(v) && isObject(out[k]) ? merge(out[k] as Json, v) : v
      const other = EXCLUSIVE[k]
      if (other && !(other in doc)) delete out[other]
    }
  }
  return out as T
}

export function getPath(doc: object, path: string[]): unknown {
  let cur: unknown = doc
  for (const k of path) {
    if (!isObject(cur)) return undefined
    cur = cur[k]
  }
  return cur
}

/** `value === undefined` removes the key ("back to the base"); empty maps are dropped. */
export function setPath(doc: CvOverrides, path: string[], value: unknown): CvOverrides {
  const rec = (node: Json, i: number): Json => {
    const k = path[i]
    const out = { ...node }
    if (i === path.length - 1) {
      if (value === undefined) delete out[k]
      else out[k] = value
    } else {
      const child = rec(isObject(node[k]) ? (node[k] as Json) : {}, i + 1)
      if (Object.keys(child).length) out[k] = child
      else delete out[k]
    }
    return out
  }
  return rec(doc as Json, 0) as CvOverrides
}
