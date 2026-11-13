// Sources, runs, settings, exclusions, hh regions.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, toQuery } from '../client'
import type {
  Area,
  EnqueueResult,
  ExclusionPage,
  Facets,
  FieldOut,
  RunOut,
  SettingsDocument,
  SettingsOut,
  SourceOut,
} from '../types'
import { keys } from './keys'

export function useSources() {
  return useQuery({
    queryKey: keys.sources,
    queryFn: () => api<SourceOut[]>('/sources'),
    // Poll while something is running so statuses and counters update by themselves.
    refetchInterval: (query) => (query.state.data?.some((s) => s.running) ? 3000 : 30000),
  })
}

export function useRuns(sourceId?: string, poll = false, limit = 100) {
  return useQuery({
    queryKey: keys.runs(sourceId, limit),
    queryFn: () => api<RunOut[]>(`/runs${toQuery({ source_id: sourceId, limit })}`),
    refetchInterval: poll ? 3000 : false,
  })
}

export function useSettings() {
  // Always fresh on open: the file may have been edited by hand or in another tab.
  return useQuery({ queryKey: keys.settings, queryFn: () => api<SettingsOut>('/settings'), staleTime: 0, refetchOnMount: 'always' })
}

export function useFields() {
  return useQuery({ queryKey: keys.fields, queryFn: () => api<FieldOut[]>('/metadata/fields'), staleTime: Infinity })
}

export function useFacets(sourceId?: string) {
  return useQuery({
    queryKey: keys.facets(sourceId),
    queryFn: () => api<Facets>(`/metadata/facets${toQuery({ source_id: sourceId })}`),
    staleTime: 60_000,
  })
}

export function useExclusions(params: { q?: string; source_id?: string; offset: number; limit: number }) {
  return useQuery({
    queryKey: keys.exclusions(params),
    queryFn: () => api<ExclusionPage>(`/exclusions${toQuery(params)}`),
  })
}

export function useAreas(enabled: boolean) {
  return useQuery({ queryKey: keys.areas, queryFn: () => api<Area[]>('/hh/areas'), enabled, staleTime: Infinity })
}

/** Invalidate everything that shows vacancies after a change. */

export function useReorderSources() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (ids: string[]) => api<void>('/sources/order', { method: 'PUT', json: { ids } }),
    onMutate: (ids) => {
      // Show the new order at once; `manual` stays first, sources not in the list keep their places.
      const rank = (s: SourceOut) => (s.platform === 'manual' ? -1 : ids.includes(s.id) ? ids.indexOf(s.id) : ids.length)
      qc.setQueryData<SourceOut[]>(keys.sources, (old) => old && [...old].sort((a, b) => rank(a) - rank(b)))
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: keys.sources })
      qc.invalidateQueries({ queryKey: keys.settings })
    },
  })
}

export function useRunSources() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (sourceIds?: string[]) =>
      sourceIds?.length === 1
        ? api<EnqueueResult>(`/sources/${sourceIds[0]}/runs`, { method: 'POST' })
        : api<EnqueueResult>('/runs', { method: 'POST', json: { source_ids: sourceIds ?? null } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.sources })
      qc.invalidateQueries({ queryKey: ['runs'] })
    },
  })
}

export function useSaveSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: ({ document: SettingsDocument; recalculate_deadline?: boolean } | { text: string }) & { version: string }) =>
      'text' in payload
        ? api<SettingsOut>('/settings/raw', { method: 'PUT', json: payload })
        : api<SettingsOut>('/settings', { method: 'PUT', json: payload }),
    onSuccess: (data) => {
      qc.setQueryData(keys.settings, data)
      qc.invalidateQueries({ queryKey: keys.sources })
      qc.invalidateQueries({ queryKey: ['stats'] })
    },
  })
}
