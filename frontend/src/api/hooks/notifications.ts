// Notifications: the template preview, the test send and a run's lists (spec 039 §7-§8).

import { useMutation, useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type {
  NotificationPreviewOut,
  NotificationPreviewRequest,
  NotificationTemplateOut,
  NotificationTestOut,
  RunVacanciesOut,
} from '../types'
import { keys } from './keys'

export function useRunVacancies(runId: number, enabled = true) {
  return useQuery({
    queryKey: keys.runVacancies(runId),
    queryFn: () => api<RunVacanciesOut>(`/runs/${runId}/vacancies`),
    enabled,
  })
}

export function useDefaultTemplate() {
  return useQuery({
    queryKey: keys.defaultTemplate,
    queryFn: () => api<NotificationTemplateOut>('/notifications/default-template'),
    staleTime: Infinity,
  })
}

export function useNotificationPreview() {
  return useMutation({
    mutationFn: (body: NotificationPreviewRequest) =>
      api<NotificationPreviewOut>('/notifications/preview', { method: 'POST', json: body }),
  })
}

export function useNotificationTest() {
  return useMutation({
    mutationFn: (body: NotificationPreviewRequest) =>
      api<NotificationTestOut>('/notifications/test', { method: 'POST', json: body }),
  })
}

export function useRunFailure(runId: number) {
  return useQuery({
    queryKey: keys.runFailure(runId),
    queryFn: () => api<{ url: string | null; files: string[] }>(`/runs/${runId}/failure`),
    staleTime: 0,
  })
}
