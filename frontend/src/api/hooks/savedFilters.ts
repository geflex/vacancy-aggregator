// Saved filter sets (spec 001 §8.2, B58).

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../client'
import type { SavedFilter } from '../types'

export function useSavedFilters() {
  return useQuery({ queryKey: ['saved-filters'], queryFn: () => api<SavedFilter[]>('/saved-filters') })
}

export function useSavedFilterMutation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, method, json }: { id?: number; method: 'POST' | 'PATCH' | 'DELETE'; json?: { name?: string; query?: string } }) =>
      api<SavedFilter | undefined>(id === undefined ? '/saved-filters' : `/saved-filters/${id}`, { method, json }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['saved-filters'] }),
  })
}
