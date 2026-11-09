import { useFacets } from '../api/hooks'
import { useLabels } from './applications'

/** Badge labels: company ids by their names from the facets. */
export function useBadgeLabels(sourceId?: string) {
  const labels = useLabels()
  const companies = useFacets(sourceId).data?.companies
  const names = new Map((companies ?? []).map(([id, name]) => [String(id), name]))
  return { ...labels, company: (id: string) => names.get(id) ?? id }
}
