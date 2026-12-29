import type { CvPurpose } from '../api/types'

const key = (name: string) => name.trim().toLowerCase()

export function matchingNames(values: unknown, registry: string[]) {
  const names = new Set(registry.map(key))
  const wanted = Array.isArray(values) ? values.filter((v): v is string => typeof v === 'string').map(key) : []
  return new Set(wanted.filter(name => names.has(name)))
}

export function matchesPurpose(item: CvPurpose | undefined, wanted: Set<string>) {
  return item?.specializations?.filter(name => wanted.has(key(name))) ?? []
}

// Sort a copy. A different order must never change the document preselected for a vacancy.
export function ranked<T>(items: T[], purpose: (item: T) => CvPurpose | undefined, wanted: Set<string>,
  score?: (item: T) => number, skillsFirst = false) {
  return items.map(item => ({
    item, match: Number(matchesPurpose(purpose(item), wanted).length > 0), score: score?.(item) ?? -1,
  })).sort((a, b) => {
    const specialization = b.match - a.match
    const skills = b.score - a.score
    return skillsFirst ? skills || specialization : specialization || skills
  }).map(row => row.item)
}
