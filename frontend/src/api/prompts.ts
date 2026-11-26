import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type { PromptConfig, PromptConfigWrite } from './types'

export const promptKeys = {
  config: ['prompts'] as const,
}

export function usePrompts() {
  return useQuery({ queryKey: promptKeys.config, queryFn: () => api<PromptConfig>('/prompts') })
}

/** The whole prompts.yaml from the settings tab (spec 050 §6.1). */
export function useSavePrompts() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: PromptConfigWrite) =>
      api<PromptConfig>('/prompts', { method: 'PUT', json: body }),
    onSuccess: (data) => {
      qc.setQueryData(promptKeys.config, data)
      // The presets' pickers and chat commands show the same library.
      qc.invalidateQueries({ queryKey: ['llm'], exact: true })
      qc.invalidateQueries({ queryKey: ['chat', 'config'] })
    },
  })
}
