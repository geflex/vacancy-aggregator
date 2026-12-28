// Editing the settings document (spec 001 §8.5).

export type Doc = Record<string, any>

/** Set a nested key; empty values remove the key so the YAML falls back to defaults. */
/** `null` removes the key too, unless `keepNull` (an explicit `null` in YAML, e.g. "off"). */
export function setPath(doc: Doc, path: string[], value: unknown, keepNull = false): Doc {
  const copy: Doc = structuredClone(doc)
  let node = copy
  for (const key of path.slice(0, -1)) node = node[key] ??= {}
  const last = path[path.length - 1]
  const empty = value === undefined || (value === null && !keepNull) || (value === '' && last !== 'template') || (Array.isArray(value) && !value.length && last !== 'keywords' && last !== 'follow_links')
  if (empty) delete node[last]
  else node[last] = value
  return copy
}
