// The places registry on the client (spec 022): a tree of countries with their cities, regions.

import { useMemo } from 'react'

import { usePlaces } from '../api/hooks'
import type { PlaceKind, PlacesOut } from '../api/types'

export interface PlaceNode {
  name: string
  kind: PlaceKind
  synonyms: string[]
  /** A city's country. */
  country?: string
}

export interface PlaceIndex {
  /** Countries, each followed by its cities, then regions: the order of the tree. */
  nodes: PlaceNode[]
  byKey: Map<string, PlaceNode>
  citiesOf: Map<string, string[]>
}

export const placeKey = (name: string) => name.trim().split(/\s+/).join(' ').toLowerCase()

const EMPTY: PlaceIndex = { nodes: [], byKey: new Map(), citiesOf: new Map() }

export function placeIndex(data?: PlacesOut): PlaceIndex {
  if (!data) return EMPTY
  const nodes: PlaceNode[] = []
  const citiesOf = new Map<string, string[]>()
  for (const c of data.countries) {
    nodes.push({ name: c.name, kind: 'country', synonyms: c.synonyms })
    citiesOf.set(placeKey(c.name), c.cities.map((city) => city.name))
    for (const city of c.cities) nodes.push({ name: city.name, kind: 'city', synonyms: city.synonyms, country: c.name })
  }
  for (const r of data.regions) nodes.push({ name: r.name, kind: 'region', synonyms: r.synonyms })
  return { nodes, byKey: new Map(nodes.map((n) => [placeKey(n.name), n])), citiesOf }
}

/** The registry as an index; empty while loading. */
export function usePlaceIndex(): PlaceIndex {
  const { data } = usePlaces()
  return useMemo(() => placeIndex(data), [data])
}

/**
 * Groups by country (spec 022 §4.2): «Варшава · Польша», «Киев, Львов · Украина»; a country
 * without a city, a region or a name unknown to the registry — as it is.
 */
export function placeGroups(place: unknown, index: PlaceIndex): string[] {
  const names = Array.isArray(place) ? place.map(String) : typeof place === 'string' ? [place] : []
  const groups = new Map<string, { title: string; cities: string[] }>()
  for (const name of names) {
    const node = index.byKey.get(placeKey(name))
    const country = node?.kind === 'city' ? node.country : undefined
    const title = country ?? node?.name ?? name
    const group = groups.get(placeKey(title)) ?? { title, cities: [] }
    if (country) group.cities.push(node!.name)
    groups.set(placeKey(title), group)
  }
  return [...groups.values()].map((g) => (g.cities.length ? `${g.cities.join(', ')} · ${g.title}` : g.title))
}

/** The location line: the place by country, or the platform's location when there is none. */
export function formatPlaces(place: unknown, location: unknown, index: PlaceIndex): string {
  const groups = placeGroups(place, index)
  if (groups.length) return groups.join('; ')
  return Array.isArray(location) ? location.map(String).join(', ') : typeof location === 'string' ? location : ''
}
