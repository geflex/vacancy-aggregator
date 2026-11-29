// The hand fill of a vacancy's metadata (spec 047 §7): propose, apply, reset.

import { useMutation, useQueryClient } from '@tanstack/react-query'

import { api } from '../client'
import type { FillApplied, FillReset, FillResult } from '../types'

export function useFillMetadata(vacancyId: number) {
  return useMutation({
    // The command is not chosen here: the fill uses `defaults.metadata` (spec 055 §7.3).
    mutationFn: () =>
      api<FillResult>(`/vacancies/${vacancyId}/metadata/fill`, {
        method: 'POST',
        json: {},
      }),
  })
}

export function useApplyMetadataFill(vacancyId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      api<FillApplied>(`/vacancies/${vacancyId}/metadata/fill/apply`, {
        method: 'POST',
        json: { values },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['vacancy'] }),
  })
}

export function useResetMetadataFill(vacancyId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (field: string) =>
      api<FillReset>(`/vacancies/${vacancyId}/metadata/fill/${encodeURIComponent(field)}`, {
        method: 'DELETE',
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['vacancy'] }),
  })
}
