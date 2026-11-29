import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { readNdjson } from '../lib/llm'
import { api, request } from './client'
import type { AnalystEvent, AnalystRun, AnalystRunsPage, AnalystStatus } from './types'

export const analystKeys = {
  status: ['analyst'] as const,
  runs: ['analyst', 'runs'] as const,
  run: (id: number) => ['analyst', 'run', id] as const,
}

export function useAnalystStatus() {
  return useQuery({ queryKey: analystKeys.status, queryFn: () => api<AnalystStatus>('/analyst') })
}

/** The journal, newest first (spec 025 §7.1); `limit` grows with «Ещё». */
export function useAnalystRuns(limit: number) {
  return useQuery({
    queryKey: [...analystKeys.runs, limit],
    queryFn: () => api<AnalystRunsPage>(`/analyst/runs?limit=${limit}`),
  })
}

export function useAnalystRun(id: number | null) {
  return useQuery({
    queryKey: analystKeys.run(id ?? 0),
    queryFn: () => api<AnalystRun>(`/analyst/runs/${id}`),
    enabled: id !== null,
  })
}

export function useMarkRun() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, wrong, comment }: { id: number; wrong: boolean; comment?: string }) =>
      api<AnalystRun>(`/analyst/runs/${id}`, { method: 'PATCH', json: { wrong, comment: comment ?? '' } }),
    onSuccess: (run) => {
      qc.setQueryData(analystKeys.run(run.id), run)
      qc.invalidateQueries({ queryKey: analystKeys.runs })
    },
  })
}

/** Ask and read the run's events as they come (spec 025 §7.3). Aborting stops the run: the
 * server keeps it as `stopped`. */
export async function streamAnalyst(question: string, commandId: string | null, onEvent: (e: AnalystEvent) => void, signal: AbortSignal): Promise<void> {
  const response = await request('/api/analyst/runs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, command_id: commandId }),
    signal,
  })
  await readNdjson(response, onEvent)
}

export const stopAnalystRun = (id: number) => api<{ stopped: boolean }>(`/analyst/runs/${id}/stop`, { method: 'POST' })
