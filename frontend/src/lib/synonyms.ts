/** Search in skill, specialization and company lists by synonyms too (spec 008 §2.2, B61). */
import type { ComboboxItem, ComboboxParsedItem, ComboboxParsedItemGroup, OptionsFilter } from '@mantine/core'
import { useMemo } from 'react'

import { useCompanies, useSkills, useSpecializations } from '../api/hooks'

/** Case, `ё`/`е` and repeated spaces ignored. */
export const searchKey = (s: string) => s.trim().split(/\s+/).join(' ').toLocaleLowerCase().replaceAll('ё', 'е')

/** An option's key (its value or label, see `searchKey`) → its synonyms. */
export type Synonyms = Map<string, string[]>

const isRegex = (s: string) => s.length > 2 && s.startsWith('/') && s.endsWith('/')

/** Entries of a registry as `Synonyms`: plain synonyms only, regexes do not take part. */
export function synonymsOf(entries: { key: string; synonyms: string[] }[]): Synonyms {
  const map: Synonyms = new Map()
  for (const { key, synonyms } of entries) {
    const own = searchKey(key)
    const plain = synonyms.filter((s) => !isRegex(s) && s.trim() && searchKey(s) !== own)
    if (plain.length) map.set(own, [...(map.get(own) ?? []), ...plain])
  }
  return map
}

const isGroup = (item: ComboboxParsedItem): item is ComboboxParsedItemGroup => 'group' in item

/**
 * Options whose label contains the search first, then those found by a synonym only — shown
 * with it ("Нагрузочное тестирование · load testing"); the limit covers both. The label is
 * changed for display only: the field takes the chosen option from its own data.
 */
export function synonymFilter(synonyms: Synonyms | undefined): OptionsFilter {
  return ({ options, search, limit }) => {
    const q = searchKey(search)
    type Found = { item: ComboboxItem; group: ComboboxParsedItemGroup | null }
    const byName: Found[] = []
    const bySynonym: Found[] = []
    const visit = (item: ComboboxItem, group: ComboboxParsedItemGroup | null) => {
      if (searchKey(item.label).includes(q)) return byName.push({ item, group })
      const own = synonyms?.get(searchKey(item.value)) ?? synonyms?.get(searchKey(item.label))
      const hit = q ? own?.find((s) => searchKey(s).includes(q)) : undefined
      if (hit) bySynonym.push({ item: { ...item, label: `${item.label} · ${hit}` }, group })
    }
    for (const item of options) {
      if (isGroup(item)) item.items.forEach((i) => visit(i, item))
      else visit(item, null)
    }
    const found = [...byName, ...bySynonym].slice(0, limit)
    // Groups keep their places and get their found items.
    const groups = new Map<ComboboxParsedItemGroup, ComboboxItem[]>()
    const out: ComboboxParsedItem[] = []
    for (const item of options) {
      if (!isGroup(item)) continue
      const items: ComboboxItem[] = []
      groups.set(item, items)
      out.push({ group: item.group, items })
    }
    for (const { item, group } of found) {
      if (group) groups.get(group)!.push(item)
      else out.push(item)
    }
    return out.filter((i) => !isGroup(i) || i.items.length)
  }
}

/** Skills by name, with synonyms of the registry. */
export function useSkillFilter(): OptionsFilter {
  const skills = useSkills().data?.skills
  return useMemo(() => synonymFilter(skills && synonymsOf(skills.map((s) => ({ key: s.name, synonyms: s.synonyms })))), [skills])
}

/** Specializations by name, with synonyms of the registry (`fallback` does not take part). */
export function useSpecializationFilter(): OptionsFilter {
  const entries = useSpecializations().data?.specializations
  return useMemo(() => synonymFilter(entries && synonymsOf(entries.map((s) => ({ key: s.name, synonyms: s.synonyms })))), [entries])
}

/** Companies, with their spellings (spec 021 §2): options are keyed by id or by the canonical name. */
export function useCompanyFilter(by: 'id' | 'name', enabled = true): OptionsFilter {
  const companies = useCompanies(enabled).data
  return useMemo(
    () => synonymFilter(companies && synonymsOf(companies.map((c) => ({ key: by === 'id' ? String(c.id) : c.name, synonyms: c.names.map((n) => n.name) })))),
    [companies, by],
  )
}
