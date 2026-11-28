// The feed review API: start, poll, edit, apply (spec 052 §5).

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from '../client'
import type {
  FeedFilters,
  FeedReviewApplyResult,
  FeedReviewItem,
  FeedReviewItemDetail,
  FeedReviewRun,
  FeedReviewStartOut,
} from '../types'

export const feedReviewKeys = {
  all: ['feed-review'] as const,
  run: (id: number) => ['feed-review', id] as const,
  items: (id: number) => ['feed-review', id, 'items'] as const,
  item: (id: number, itemId: number) => ['feed-review', id, 'items', itemId] as const,
}

export function useFeedReview(
  id: number | null,
  interval: number | ((query: { state: { data?: FeedReviewRun } }) => number | false) = 0,
) {
  return useQuery({
    queryKey: feedReviewKeys.run(id ?? 0),
    queryFn: () => api<FeedReviewRun>(`/feed-reviews/${id}`),
    enabled: id !== null,
    refetchInterval: interval as never,
  })
}

export function useFeedReviewItems(id: number | null) {
  return useQuery({
    queryKey: feedReviewKeys.items(id ?? 0),
    queryFn: () => api<FeedReviewItem[]>(`/feed-reviews/${id}/items`),
    enabled: id !== null,
  })
}

export function useStartFeedReview() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ filters, sort }: { filters: FeedFilters; sort: string }) =>
      api<FeedReviewStartOut>('/feed-reviews', {
        method: 'POST',
        json: { filters, sort, order: 'desc' },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: feedReviewKeys.all }),
  })
}

function useRunMutation<TVariables, TData = FeedReviewRun>(
  id: number,
  path: string,
  method = 'POST',
) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body?: TVariables) =>
      api<TData>(`/feed-reviews/${id}${path}`, { method, json: body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: feedReviewKeys.run(id) })
      qc.invalidateQueries({ queryKey: feedReviewKeys.items(id) })
      qc.invalidateQueries({ queryKey: ['feed'] })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

export function useStopFeedReview(id: number) {
  return useRunMutation<void>(id, '/stop')
}

export function useResumeFeedReview(id: number) {
  return useRunMutation<void>(id, '/resume')
}

export function useFinishFeedReview(id: number) {
  return useRunMutation<void>(id, '/finish')
}

export function useApplyFeedReview(id: number) {
  return useRunMutation<{ action_ids: number[] }, { results: FeedReviewApplyResult[] }>(
    id,
    '/apply',
  )
}

export function useRejectFeedReview(id: number) {
  return useRunMutation<{ action_ids: number[] }, { results: FeedReviewApplyResult[] }>(
    id,
    '/reject',
  )
}

export function useFeedReviewItemAction(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      itemId,
      action,
      body,
    }: {
      itemId: number
      action: 'patch' | 'tailor' | 'letter' | 'continue' | 'skip' | 'metadata' | 'retry'
      body?: unknown
    }) =>
      api<FeedReviewItemDetail>(
        `/feed-reviews/${id}/items/${itemId}${action === 'patch' ? '' : `/${action}`}`,
        {
          method: action === 'patch' ? 'PATCH' : 'POST',
          json: body,
        },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: feedReviewKeys.run(id) })
      qc.invalidateQueries({ queryKey: feedReviewKeys.items(id) })
      qc.invalidateQueries({ queryKey: ['feed'] })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

export function useUndoFeedReviewAction(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (actionId: number) =>
      api<FeedReviewItemDetail>(`/feed-reviews/${id}/actions/${actionId}/undo`, {
        method: 'POST',
        json: {},
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: feedReviewKeys.run(id) })
      qc.invalidateQueries({ queryKey: feedReviewKeys.items(id) })
      qc.invalidateQueries({ queryKey: ['feed'] })
      qc.invalidateQueries({ queryKey: ['vacancy'] })
    },
  })
}

export function useFeedReviewItem(id: number | null, itemId: number | null) {
  return useQuery({
    queryKey: feedReviewKeys.item(id ?? 0, itemId ?? 0),
    queryFn: () => api<FeedReviewItemDetail>(`/feed-reviews/${id}/items/${itemId}`),
    enabled: id !== null && itemId !== null,
  })
}
