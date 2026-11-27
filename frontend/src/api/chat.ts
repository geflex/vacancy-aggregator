import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, request } from './client'
import type {
  Chat,
  ChatConfig,
  ChatConfigWrite,
  ChatDetail,
  ChatEvent,
  Draft,
  DraftSaved,
} from './types'
import { readNdjson } from '../lib/llm'

export type ChatFilter = 'all' | 'none' | number

export const chatKeys = {
  config: ['chat', 'config'] as const,
  /** Every chat list of both screens; a filter is a key of its own (issue #211). */
  list: ['chat', 'chats'] as const,
  chats: (vacancy: ChatFilter) => ['chat', 'chats', vacancy] as const,
  chat: (id: number) => ['chat', 'chat', id] as const,
  drafts: (vacancyId: number) => ['draft', vacancyId] as const,
}

const chatsPath = (vacancyId: number | null) =>
  vacancyId === null ? '/chats' : `/vacancies/${vacancyId}/chats`

export function useChatConfig() {
  return useQuery({ queryKey: chatKeys.config, queryFn: () => api<ChatConfig>('/chat/config') })
}

/** The whole chat.yaml from the settings tab (spec 045 §4.6). */
export function useSaveChatConfig() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: ChatConfigWrite) =>
      api<ChatConfig>('/chat/config', { method: 'PUT', json: body }),
    onSuccess: (data) => qc.setQueryData(chatKeys.config, data),
  })
}

/** The list of both chat screens: all chats, the general ones, or one vacancy (issue #211). */
export function useChats(vacancy: ChatFilter) {
  return useQuery({
    queryKey: chatKeys.chats(vacancy),
    queryFn: () => api<Chat[]>(`/chats?vacancy=${vacancy}`),
  })
}

export function useChat(id: number | null) {
  return useQuery({
    queryKey: chatKeys.chat(id ?? 0),
    queryFn: () => api<ChatDetail>(`/chats/${id}`),
    enabled: id !== null,
  })
}

export function useCreateChat(vacancyId: number | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: {
      cv_variant_id?: number | null
      preset_id?: string | null
      context_vacancy_id?: number | null
    }) => api<Chat>(chatsPath(vacancyId), { method: 'POST', json: body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: chatKeys.list }),
  })
}

export function usePatchChat() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: number
      title?: string
      cv_variant_id?: number | null
      preset_id?: string | null
      context_vacancy_id?: number | null
    }) => api<Chat>(`/chats/${id}`, { method: 'PATCH', json: body }),
    onSuccess: (data) => {
      qc.setQueryData(chatKeys.chat(data.id), (old: ChatDetail | undefined) =>
        old ? { ...old, ...data } : old,
      )
      qc.invalidateQueries({ queryKey: chatKeys.list })
    },
  })
}

export function useDeleteChat() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api<void>(`/chats/${id}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: chatKeys.list }),
  })
}

/** The active branch switch: a normal API call, not a stream. */
export function useActivateVersion() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ chatId, messageId }: { chatId: number; messageId: number }) =>
      api<ChatDetail>(`/chats/${chatId}/activate`, {
        method: 'POST',
        json: { message_id: messageId },
      }),
    onSuccess: (data) => {
      qc.setQueryData(chatKeys.chat(data.id), data)
      qc.invalidateQueries({ queryKey: chatKeys.list })
    },
  })
}

async function stream(
  path: string,
  body: unknown,
  onEvent: (e: ChatEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await request(`/api${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  await readNdjson(response, onEvent)
}

export const sendMessage = (
  chatId: number,
  body: { content: string; command?: string | null; preset_id?: string | null; parent_id?: number | null },
  onEvent: (e: ChatEvent) => void,
  signal: AbortSignal,
) => stream(`/chats/${chatId}/messages`, body, onEvent, signal)

export const regenerateMessage = (
  chatId: number,
  messageId: number,
  onEvent: (e: ChatEvent) => void,
  signal: AbortSignal,
) => stream(`/chats/${chatId}/regenerate`, { message_id: messageId }, onEvent, signal)

export function useSaveMessageDraft(chatId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (messageId: number) =>
      api<DraftSaved>(`/chats/${chatId}/messages/${messageId}/save-draft`, { method: 'POST' }),
    onSuccess: (data) => {
      qc.setQueryData(chatKeys.chat(chatId), (old: ChatDetail | undefined) =>
        old
          ? {
              ...old,
              messages: old.messages.map((m) => (m.id === data.message.id ? data.message : m)),
            }
          : old,
      )
      qc.invalidateQueries({ queryKey: ['draft'] })
    },
  })
}

export function useDraft(vacancyId: number, enabled = true) {
  return useQuery({
    queryKey: chatKeys.drafts(vacancyId),
    queryFn: () => api<Draft | null>(`/vacancies/${vacancyId}/cover-letter-draft`),
    enabled,
  })
}

export function useSaveDraft(vacancyId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: {
      text: string
      lang?: 'ru' | 'en'
      cv_variant_id?: number | null
      source: 'manual' | 'generation' | 'chat'
      generation_id?: number | null
    }) =>
      api<Draft | null>(`/vacancies/${vacancyId}/cover-letter-draft`, {
        method: 'PUT',
        json: body,
      }),
    onSuccess: (data) => qc.setQueryData(chatKeys.drafts(vacancyId), data),
  })
}

export function useDeleteDraft(vacancyId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () =>
      api<void>(`/vacancies/${vacancyId}/cover-letter-draft`, { method: 'DELETE' }),
    onSuccess: () => qc.setQueryData(chatKeys.drafts(vacancyId), null),
  })
}
