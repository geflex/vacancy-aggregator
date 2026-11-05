// The place picker (spec 022 §4.1, §4.2): countries with their cities in one list, as a tree.

import { Group, MultiSelect, type MultiSelectProps, Text } from '@mantine/core'
import type { ComboboxItem, ComboboxParsedItem, OptionsFilter } from '@mantine/core'
import { IconCheck } from '@tabler/icons-react'

import { type PlaceIndex, type PlaceNode, placeKey } from '../lib/places'
import { searchKey } from '../lib/synonyms'

interface Props extends Omit<MultiSelectProps, 'data' | 'value' | 'onChange' | 'filter' | 'renderOption'> {
  index: PlaceIndex
  value: string[]
  onChange: (value: string[]) => void
  /** Vacancies per node: only nodes that have them are listed, with the number (the filter). */
  counts?: Map<string, number>
  /** Items before the tree («не задано» of the filter); not places. */
  leading?: ComboboxItem[]
}

const isItem = (item: ComboboxParsedItem): item is ComboboxItem => 'value' in item

/** Words to search by: a `/regex/` synonym gives its alternatives without the regex syntax. */
function searchWords(synonym: string): string[] {
  if (!(synonym.length > 2 && synonym.startsWith('/') && synonym.endsWith('/'))) return [synonym]
  return synonym
    .slice(1, -1)
    .replace(/\(\?[^)]*\)/g, '')
    .split('|')
    .map((part) => part.replace(/\\[bBwWsSdD][*+?]?|\[[^\]]*\][*+?]?|[()^$*+?]/g, '').trim())
    .filter(Boolean)
}

/**
 * A country selected covers its cities (they are checked and disabled); search matches names and
 * synonyms, and a city found brings its country along.
 */
export function PlaceSelect({ index, value, onChange, counts, leading = [], ...props }: Props) {
  const selected = new Set(value.map(placeKey))
  const label = (node: PlaceNode) => {
    const n = counts?.get(placeKey(node.name))
    return n === undefined ? node.name : `${node.name} (${n})`
  }
  const listed = index.nodes.filter((n) => !counts || counts.has(placeKey(n.name)))
  const byCount = (a: PlaceNode, b: PlaceNode) => (counts ? (counts.get(placeKey(b.name)) ?? 0) - (counts.get(placeKey(a.name)) ?? 0) : 0)
  const roots = listed.filter((n) => n.kind !== 'city').sort(byCount)
  const cities = (country: string) => listed.filter((n) => n.kind === 'city' && n.country === country).sort(byCount)
  const covered = (node: PlaceNode) => node.kind === 'city' && !!node.country && selected.has(placeKey(node.country))
  const items: ComboboxItem[] = []
  for (const root of roots) {
    items.push({ value: root.name, label: label(root) })
    for (const city of cities(root.name)) items.push({ value: city.name, label: label(city), disabled: covered(city) })
  }
  // A selected name the list does not have (not in the registry, no vacancies): still shown.
  // Leading items («не задано») are already in the list.
  const known = new Set([...leading, ...items].map((i) => placeKey(i.value)))
  const unknown = value.filter((v) => !known.has(placeKey(v))).map((v) => ({ value: v, label: v }))
  const data = [...leading, ...unknown, ...items]

  const filter: OptionsFilter = ({ options, search }) => {
    const q = searchKey(search)
    if (!q) return options
    const hit = (item: ComboboxItem) => {
      const node = index.byKey.get(placeKey(item.value))
      const words = [item.label, ...(node?.synonyms ?? []).flatMap(searchWords)]
      return words.some((w) => searchKey(w).includes(q))
    }
    const found = new Set(options.filter(isItem).filter(hit).map((i) => placeKey(i.value)))
    for (const k of [...found]) {
      const country = index.byKey.get(k)?.country
      if (country) found.add(placeKey(country))
    }
    return options.filter((o) => isItem(o) && found.has(placeKey(o.value)))
  }

  const change = (next: string[]) => {
    // A country picked: its cities are covered by it.
    const countries = new Set(next.filter((v) => index.byKey.get(placeKey(v))?.kind === 'country').map(placeKey))
    onChange(next.filter((v) => {
      const country = index.byKey.get(placeKey(v))?.country
      return !country || !countries.has(placeKey(country))
    }))
  }

  return (
    <MultiSelect
      searchable
      withCheckIcon={false}
      {...props}
      data={data}
      value={value}
      onChange={change}
      filter={filter}
      renderOption={({ option, checked }) => {
        const node = index.byKey.get(placeKey(option.value))
        const city = node?.kind === 'city'
        const on = checked || (node ? covered(node) : false)
        return (
          <Group gap={6} wrap="nowrap" pl={city ? 'md' : 0}>
            {on ? <IconCheck size={12} /> : <span style={{ width: 12 }} />}
            <Text size="sm" fw={city || !node ? undefined : 500}>{option.label}</Text>
          </Group>
        )
      }}
    />
  )
}
