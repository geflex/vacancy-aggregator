// Applications, the board, today's stats (specs 002, 014).

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, toQuery } from '../client'
import type { ApplicationCatalog, BoardItem, DayStats, TodayStats, VacancyItem } from '../types'
import { useInvalidateVacancies } from './feed'
import { keys } from './keys'

export function useToday() {
  return useQuery({ queryKey: keys.today, queryFn: () => api<TodayStats>('/stats/today'), refetchInterval: 60_000 })
}

export function useDailyStats(start?: string, end?: string) {
  return useQuery({ queryKey: keys.daily(start, end), queryFn: () => api<DayStats[]>(`/stats/daily${toQuery({ start, end })}`) })
}

export function useCatalog() {
  return useQuery({ queryKey: keys.catalog, queryFn: () => api<ApplicationCatalog>('/applications/catalog'), staleTime: Infinity })
}

export function useBoard(params: { source_id?: string; priority?: number[]; q?: string }) {
  return useQuery({ queryKey: keys.board(params), queryFn: () => api<BoardItem[]>(`/applications${toQuery(params)}`) })
}

export function useBoardCandidates(params: { source_id?: string; priority?: number[]; q?: string }) {
  return useQuery({
    queryKey: keys.candidates(params),
    queryFn: () => api<VacancyItem[]>(`/applications/candidates${toQuery(params)}`),
  })
}

/** Any change of a vacancy's application / priority / notes: refresh everything that shows it. */
export function useApplicationMutation() {
  const invalidate = useInvalidateVacancies()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ path, method, json, body }: { path: string; method: string; json?: unknown; body?: FormData }) =>
      api<unknown>(path, { method, json, body }),
    onSuccess: () =>
      Promise.all([invalidate(), qc.invalidateQueries({ queryKey: ['board'] }), qc.invalidateQueries({ queryKey: ['cv'] })]),
  })
}
