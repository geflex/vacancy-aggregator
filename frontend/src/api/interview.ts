import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { readNdjson } from '../lib/llm'
import { api, request } from './client'
import type {
  InterviewAnswer,
  InterviewCreate,
  InterviewEvent,
  InterviewSession,
  InterviewSessionSummary,
  InterviewStatus,
  InterviewTopic,
  InterviewTopicAnswer,
  InterviewVacancyPlan,
} from './types'

export const interviewKeys = {
  all: ['interview'] as const,
  status: ['interview', 'status'] as const,
  sessions: (vacancyId?: number) => ['interview', 'sessions', vacancyId ?? null] as const,
  session: (id: number) => ['interview', 'session', id] as const,
  topics: ['interview', 'topics'] as const,
  topicAnswers: (topic: string) => ['interview', 'topic-answers', topic] as const,
  plan: (vacancyId: number) => ['interview', 'plan', vacancyId] as const,
}

export function useInterviewStatus() {
  return useQuery({ queryKey: interviewKeys.status, queryFn: () => api<InterviewStatus>('/interview') })
}

export function useVacancyPlan(vacancyId: number, enabled: boolean) {
  return useQuery({
    queryKey: interviewKeys.plan(vacancyId),
    queryFn: () => api<InterviewVacancyPlan>(`/interview/vacancies/${vacancyId}/plan`),
    enabled,
  })
}

export function useInterviewSessions(vacancyId?: number) {
  return useQuery({
    queryKey: interviewKeys.sessions(vacancyId),
    queryFn: () => api<InterviewSessionSummary[]>(`/interview/sessions${vacancyId ? `?vacancy_id=${vacancyId}` : ''}`),
  })
}

export function useInterviewSession(id: number) {
  return useQuery({ queryKey: interviewKeys.session(id), queryFn: () => api<InterviewSession>(`/interview/sessions/${id}`) })
}

export function useInterviewTopics() {
  return useQuery({ queryKey: interviewKeys.topics, queryFn: () => api<InterviewTopic[]>('/interview/topics') })
}

/** The questions on a topic from every session, newest first (spec 026 §8.5). */
export function useTopicAnswers(topic: string | null) {
  return useQuery({
    queryKey: interviewKeys.topicAnswers(topic ?? ''),
    queryFn: () => api<InterviewTopicAnswer[]>(`/interview/answers?topic=${encodeURIComponent(topic ?? '')}`),
    enabled: !!topic,
  })
}

export function useMarkGrade() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, wrong, comment }: { id: number; wrong: boolean; comment?: string }) =>
      api<InterviewAnswer>(`/interview/answers/${id}`, { method: 'PATCH', json: { wrong_grade: wrong, comment: comment ?? '' } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: interviewKeys.all }),
  })
}

export function useDeleteSession() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api<void>(`/interview/sessions/${id}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: interviewKeys.all }),
  })
}

async function stream(path: string, body: unknown, onEvent: (e: InterviewEvent) => void, signal?: AbortSignal): Promise<void> {
  const response = await request(`/api${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })
  await readNdjson(response, onEvent)
}

/** A new session: its id comes first, then the steps to the first question (spec 026 §8.4). */
export const startSession = (body: InterviewCreate, onEvent: (e: InterviewEvent) => void, signal?: AbortSignal) =>
  stream('/interview/sessions', body, onEvent, signal)

/** The answer (or «Не знаю»): the grade, then the next question or the summary. */
export const answerSession = (id: number, reply: { answer?: string; dont_know?: boolean }, onEvent: (e: InterviewEvent) => void, signal?: AbortSignal) =>
  stream(`/interview/sessions/${id}/answer`, reply, onEvent, signal)

/** Repeat a step that failed (the provider, the network) or was cut off. */
export const continueSession = (id: number, onEvent: (e: InterviewEvent) => void, signal?: AbortSignal) =>
  stream(`/interview/sessions/${id}/continue`, undefined, onEvent, signal)

export const finishSession = (id: number, onEvent: (e: InterviewEvent) => void, signal?: AbortSignal) =>
  stream(`/interview/sessions/${id}/finish`, undefined, onEvent, signal)
