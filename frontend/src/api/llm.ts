import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, toQuery } from './client'
import type { AnalystPreset, GenerationDetail, InterviewPreset, GenerationFilters, GenerationsPage, GenerationSummaryRow, LlmConfig, LlmKeyStatus, LlmPreset, LlmProvider, MetadataPreset, TailorPreset } from './types'

export const llmKeys = {
  config: ['llm'] as const,
  generations: (filters: GenerationFilters) => ['llm', 'generations', filters] as const,
  generation: (id: number) => ['llm', 'generation', id] as const,
  summary: ['llm', 'generations', 'summary'] as const,
  allGenerations: ['llm', 'generations'] as const,
}

export function useLlmConfig() {
  return useQuery({ queryKey: llmKeys.config, queryFn: () => api<LlmConfig>('/llm') })
}

/** The whole llm.yaml from the settings tab (spec 015 §6). */
export function useSaveLlmConfig() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: {
      providers: LlmProvider[]
      presets: LlmPreset[]
      default_preset: string | null
      version: string
      /** Not sent — kept as they are (spec 025 §6). */
      analyst_presets?: AnalystPreset[]
      default_analyst_preset?: string | null
      interview_presets?: InterviewPreset[]
      default_interview_preset?: string | null
      tailor_presets?: TailorPreset[]
      default_tailor_preset?: string | null
      metadata_presets?: MetadataPreset[]
      default_metadata_preset?: string | null
    }) =>
      api<LlmConfig>('/llm', { method: 'PUT', json: body }),
    onSuccess: (data) => qc.setQueryData(llmKeys.config, data),
  })
}

/** A preset from the cover-letter dialog: a new one or over the chosen one (spec 015 §4.2 p.2). */
export function useSavePreset() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ preset, create }: { preset: LlmPreset; create: boolean }) =>
      create
        ? api<LlmConfig>('/llm/presets', { method: 'POST', json: preset })
        : api<LlmConfig>(`/llm/presets/${encodeURIComponent(preset.id)}`, { method: 'PUT', json: preset }),
    onSuccess: (data) => qc.setQueryData(llmKeys.config, data),
  })
}

export function useSetLlmKey() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ provider, value }: { provider: string; value: string | null }) =>
      api<LlmKeyStatus>(`/llm/keys/${encodeURIComponent(provider)}`, value === null ? { method: 'DELETE' } : { method: 'PUT', json: { value } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: llmKeys.config, exact: true }),
  })
}

export function useGenerations(filters: GenerationFilters, enabled = true) {
  return useQuery({
    queryKey: llmKeys.generations(filters),
    queryFn: () => api<GenerationsPage>(`/llm/generations${toQuery(filters as Record<string, unknown>)}`),
    placeholderData: keepPreviousData,
    enabled,
  })
}

export function useGeneration(id: number | null) {
  return useQuery({
    queryKey: llmKeys.generation(id ?? 0),
    queryFn: () => api<GenerationDetail>(`/llm/generations/${id}`),
    enabled: id !== null,
  })
}

export function useGenerationSummary() {
  return useQuery({ queryKey: llmKeys.summary, queryFn: () => api<GenerationSummaryRow[]>('/llm/generations/summary') })
}

export function useRateGeneration() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number; rating?: number | null; note?: string }) =>
      api<GenerationDetail>(`/llm/generations/${id}`, { method: 'PATCH', json: body }),
    onSuccess: (data) => {
      qc.setQueryData(llmKeys.generation(data.id), data)
      qc.invalidateQueries({ queryKey: llmKeys.allGenerations })
    },
  })
}

export function useDeleteGenerations() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (ids: number[]) => api<void>('/llm/generations/delete', { method: 'POST', json: { ids } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: llmKeys.allGenerations }),
  })
}
