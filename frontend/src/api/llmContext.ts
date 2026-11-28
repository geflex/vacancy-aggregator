import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type { LlmContext, LlmContextWrite } from './types'

export const llmContextKeys = {
  all: ['llm-context'] as const,
}

export function useLlmContext() {
  return useQuery({
    queryKey: llmContextKeys.all,
    queryFn: () => api<LlmContext>('/llm-context'),
  })
}

/** Saving the document: a stale `version` (edited elsewhere) is a 409 (spec 053 §6). */
export function useSaveLlmContext() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: LlmContextWrite) =>
      api<LlmContext>('/llm-context', { method: 'PUT', json: body }),
    onSuccess: (data) => qc.setQueryData(llmContextKeys.all, data),
  })
}
