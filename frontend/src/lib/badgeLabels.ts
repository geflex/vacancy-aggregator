import { useFacets } from '../api/hooks'
import { useLabels } from './applications'
import { useSourceLabels } from './sourceLabels'

/** Badge labels: company ids by their names from the facets, sources by their names. */
export function useBadgeLabels(sourceId?: string) {
  const labels = useLabels()
  const companies = useFacets(sourceId).data?.companies
  const names = new Map((companies ?? []).map(([id, name]) => [String(id), name]))
  const sources = useSourceLabels()
  return { ...labels, company: (id: string) => names.get(id) ?? id, source: sources.label }
}
