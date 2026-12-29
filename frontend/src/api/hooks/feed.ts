// The feed and vacancies.

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { notifications } from '@mantine/notifications'
import { api, toQuery } from '../client'
import type {
  CompareOut,
  DedupStatus,
  DuplicatesQuery,
  FeedFilters,
  FeedPage,
  HideReason,
  SimilarItem,
  VacancyCreate,
  VacancyDetail,
  VacancyDuplicates,
  VacancyRevision,
} from '../types'
import { keys } from './keys'

export function useFeed(filters: FeedFilters, enabled = true) {
  return useInfiniteQuery({
    enabled,
    queryKey: keys.feed(filters),
    queryFn: ({ pageParam }) =>
      api<FeedPage>(`/vacancies${toQuery({ ...filters, cursor: pageParam, limit: 30 })}`),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
}

/** `sourceId`: pending groups count only those with vacancies of this source (spec 004 §4). */
export function useDedupStatus(sourceId?: string) {
  return useQuery({
    queryKey: ['dedup-status', sourceId ?? null],
    queryFn: () => api<DedupStatus>(`/dedup/status${toQuery({ source_id: sourceId })}`),
    refetchInterval: 30_000,
  })
}

export function useVacancy(id: number, enabled = true) {
  return useQuery({
    queryKey: keys.vacancy(id),
    queryFn: () => api<VacancyDetail>(`/vacancies/${id}`),
    enabled,
  })
}

/** What the platform changed in the vacancy, newest first (spec 028 §5). */
export function useRevisions(id: number, enabled = true) {
  return useQuery({
    queryKey: keys.revisions(id),
    queryFn: () => api<VacancyRevision[]>(`/vacancies/${id}/revisions`),
    enabled,
  })
}

export function useSimilar(id: number, threshold?: number) {
  return useQuery({
    queryKey: keys.similar(id, threshold),
    queryFn: () => api<SimilarItem[]>(`/vacancies/${id}/similar${toQuery({ threshold })}`),
  })
}

/** The duplicates tab and the counters of the card (spec 042 §6). */
export function useDuplicates(id: number, query: DuplicatesQuery) {
  return useQuery({
    queryKey: keys.duplicates(id, query),
    queryFn: () => api<VacancyDuplicates>(`/vacancies/${id}/duplicates${toQuery({ ...query })}`),
  })
}

/** Vacancies of both sides' positions and the merge of their metadata (spec 006 §4). */
export function useCompare(ids: number[]) {
  return useQuery({
    queryKey: keys.compare(ids),
    queryFn: () => api<CompareOut>(`/compare${toQuery({ ids })}`),
    enabled: ids.length >= 2,
  })
}


export function useInvalidateVacancies() {
  const qc = useQueryClient()
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ['feed'] }),
      qc.invalidateQueries({ queryKey: ['board'] }),
      qc.invalidateQueries({ queryKey: ['vacancy'] }),
      qc.invalidateQueries({ queryKey: ['similar'] }),
      qc.invalidateQueries({ queryKey: ['duplicates'] }),
      qc.invalidateQueries({ queryKey: keys.sources }),
      qc.invalidateQueries({ queryKey: ['facets'] }),
      qc.invalidateQueries({ queryKey: ['exclusions'] }),
      qc.invalidateQueries({ queryKey: ['dedup-status'] }),
      qc.invalidateQueries({ queryKey: ['compare'] }),
      qc.invalidateQueries({ queryKey: ['stats'] }),
      // Matches use the position's skills (spec 011 §6.6): a metadata edit or a link changes them.
      qc.invalidateQueries({ queryKey: ['cv', 'matches'] }),
      qc.invalidateQueries({ queryKey: ['cv', 'vacancy-skills'] }),
    ])
}

/** Today's progress and the deadline policy (spec 014 §4); polled so the day rolls over. */

export function useCreateVacancy() {
  const invalidate = useInvalidateVacancies()
  return useMutation({
    mutationFn: (body: VacancyCreate) => api<VacancyDetail>('/vacancies', { method: 'POST', json: body }),
    onSuccess: invalidate,
  })
}

type HidePatch = { id: number; hidden?: boolean; notes?: string; hide_reasons?: HideReason[] }

export function useSetHidden() {
  const invalidate = useInvalidateVacancies()
  return useMutation({
    // Notes and hiding reasons go in the same request (spec §8.1, 029 §3.2); unsent ones stay.
    mutationFn: ({ id, ...body }: HidePatch) =>
      api<VacancyDetail>(`/vacancies/${id}`, {
        method: 'PATCH',
        json: Object.fromEntries(Object.entries(body).filter(([, v]) => v !== undefined)),
      }),
    onSuccess: invalidate,
  })
}

/** «Оставить»: drop the mark «returned» of the position (spec 029 §4.3). */
export function useKeepReturned() {
  const invalidate = useInvalidateVacancies()
  return useMutation({
    mutationFn: (id: number) => api<VacancyDetail>(`/vacancies/${id}/keep`, { method: 'POST' }),
    onSuccess: invalidate,
  })
}

/** Delete one vacancy (spec §5.4); `exclude: false` — «Не исключать». */
export function useDeleteVacancy() {
  const invalidate = useInvalidateVacancies()
  return useMutation({
    mutationFn: ({ id, exclude }: { id: number; exclude: boolean; manual: boolean }) =>
      api<void>(`/vacancies/${id}?exclude=${exclude}`, { method: 'DELETE' }),
    onSuccess: (_, { exclude, manual }) => {
      notifications.show({ message: exclude && !manual ? 'Вакансия удалена и добавлена в список исключённых' : 'Вакансия удалена' })
      invalidate()
    },
  })
}

/** The new order of `sources` in settings.yaml, dragged on the sources page (spec §8.1, §8.4). */

export function useMarkSeen() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (feedKey: string) => api<void>(`/feeds/${encodeURIComponent(feedKey)}/seen`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.sources }),
  })
}

/** The skills registry (spec 007); polled while vacancies are being re-extracted. */
