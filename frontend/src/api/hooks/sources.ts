// Sources, runs, settings, exclusions, hh regions.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, toQuery } from '../client'
import { PLATFORM_LABELS } from '../../lib/format'
import { LANGUAGE_DEFAULTS, type VacancyLanguageSettings } from '../../lib/languages'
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
  YamlFile,
} from '../types'
import { keys } from './keys'

export function useSources(includeEmpty = false) {
  return useQuery({
    queryKey: includeEmpty ? [...keys.sources, 'all'] : keys.sources,
    queryFn: () => api<SourceOut[]>(includeEmpty ? '/sources?include_empty_manual=true' : '/sources'),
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

export function useSettings(enabled = true) {
  // Always fresh on open: the file may have been edited by hand or in another tab.
  return useQuery({ enabled, queryKey: keys.settings, queryFn: () => api<SettingsOut>('/settings'), staleTime: 0, refetchOnMount: 'always' })
}

/** `vacancy_language` of the settings for the cards (spec 030 §6.1): the cached settings, not
 * fetched again by every card. */
export function useLanguageSettings(): Required<VacancyLanguageSettings> {
  const settings = useQuery({ queryKey: keys.settings, queryFn: () => api<SettingsOut>('/settings'), staleTime: 60_000 })
  return { ...LANGUAGE_DEFAULTS, ...(settings.data?.effective.vacancy_language as VacancyLanguageSettings | undefined) }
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

export function useExclusions(params: { q?: string; source_id?: string; reason?: string; offset: number; limit: number }) {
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
      const rank = (s: SourceOut) => (!s.has_connector ? -1 : ids.includes(s.id) ? ids.indexOf(s.id) : ids.length)
      qc.setQueriesData<SourceOut[]>({ queryKey: keys.sources }, (old) => old && [...old].sort((a, b) => rank(a) - rank(b)))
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

/** llm.yaml, skills.yaml, specializations.yaml, places.yaml as text (spec 001 §8.5). */
export function useYamlFiles(enabled: boolean) {
  return useQuery({ queryKey: keys.yamlFiles, queryFn: () => api<YamlFile[]>('/settings/yaml'), enabled })
}

/** What reads a file: its registry tab and whatever shows its data. */
const YAML_DEPENDENTS: Record<YamlFile['name'], (readonly unknown[])[]> = {
  llm: [['llm'], ['chat']],
  prompts: [['prompts'], ['llm'], ['chat']],
  skills: [keys.skills, ['facets']],
  specializations: [keys.specializations, ['facets']],
  places: [keys.places, ['facets']],
}

export function useSaveYamlFile() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ name, text, version }: { name: YamlFile['name']; text: string; version: string }) =>
      api<YamlFile>(`/settings/yaml/${name}`, { method: 'PUT', json: { text, version } }),
    onSuccess: (data) => {
      qc.setQueryData<YamlFile[]>(keys.yamlFiles, (files) => files?.map((f) => (f.name === data.name ? data : f)))
      for (const queryKey of YAML_DEPENDENTS[data.name]) qc.invalidateQueries({ queryKey })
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

export function usePlatformLabels() {
  const labels = useQuery({
    queryKey: ['platforms'],
    queryFn: () => api<Record<string, string>>('/platforms'),
    staleTime: 60_000,
  })
  return labels.data ?? PLATFORM_LABELS
}
