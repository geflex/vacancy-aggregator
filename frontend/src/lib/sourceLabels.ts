import { useSources } from '../api/hooks'
import { PLATFORM_LABELS } from './format'

/**
 * Source ids by their labels for the feed filter (spec §8.2, #229): the URL keeps ids, the field
 * shows names; equal names are told apart by their platform.
 */
export function useSourceLabels() {
  const sources = useSources().data ?? []
  const counts = new Map<string, number>()
  for (const s of sources) counts.set(s.name, (counts.get(s.name) ?? 0) + 1)
  const entries = sources.map((s) => ({
    id: s.id,
    // A source without a name is shown by its id; the platform tells equal names apart.
    label: `${s.name || s.id}${(counts.get(s.name) ?? 0) > 1 ? ` · ${PLATFORM_LABELS[s.platform] ?? s.platform}` : ''}`,
  }))
  const byId = new Map(entries.map((e) => [e.id, e.label]))
  const byLabel = new Map(entries.map((e) => [e.label, e.id]))
  return {
    label: (id: string) => byId.get(id) ?? id,
    id: (label: string) => byLabel.get(label),
    labels: entries.map((e) => e.label),
  }
}
