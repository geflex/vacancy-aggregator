// The decisions queue: list, counter, edits and bulk applying (spec 054 §5).

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from '../client'
import type {
  ReviewApplyResult,
  ReviewFilter,
  ReviewItem,
  ReviewList,
  ReviewQuery,
} from '../types'

export const reviewKeys = {
  all: ['review'] as const,
  list: (params: ReviewQuery) => ['review', 'list', params] as const,
  count: ['review', 'count'] as const,
}

function queryString(params: ReviewQuery): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '' || value === false) continue
    search.set(key, String(value))
  }
  return search.toString()
}

function invalidate(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: reviewKeys.all })
  qc.invalidateQueries({ queryKey: ['feed-review'] })
  qc.invalidateQueries({ queryKey: ['feed'] })
  qc.invalidateQueries({ queryKey: ['vacancy'] })
  qc.invalidateQueries({ queryKey: ['tasks'] })
}

export function useReviewQueue(params: ReviewQuery) {
  return useInfiniteQuery({
    queryKey: reviewKeys.list(params),
    queryFn: ({ pageParam }) =>
      api<ReviewList>(`/reviews?${queryString({ ...params, offset: pageParam })}`),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0)
      return loaded < last.total ? loaded : undefined
    },
    // A run in progress updates the queue and the progress strip; a quiet screen does not poll.
    refetchInterval: (query) =>
      (query.state.data?.pages[0]?.active_runs.length ?? 0) > 0 ? 3000 : false,
  })
}

/** The queue counter of the sidebar: awaiting decisions and pauses. */
export function useReviewPendingCount() {
  return useQuery({
    queryKey: reviewKeys.count,
    queryFn: () => api<ReviewList>('/reviews?status=awaiting&limit=1'),
    select: (data) => data.facets.status.awaiting ?? 0,
    refetchInterval: 60000,
  })
}

export function useReviewPatch() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ itemId, body }: { itemId: number; body: Record<string, unknown> }) =>
      api<ReviewItem>(`/reviews/items/${itemId}`, { method: 'PATCH', json: body }),
    onSuccess: () => invalidate(qc),
  })
}

export function useReviewApply() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: {
      action_ids?: number[]
      filters?: ReviewFilter
      excluded_action_ids?: number[]
      exclude?: boolean
    }) =>
      api<{ results: ReviewApplyResult[] }>('/reviews/apply', {
        method: 'POST',
        json: body,
      }),
    onSuccess: () => invalidate(qc),
  })
}

export function useReviewReject() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: {
      action_ids?: number[]
      item_ids?: number[]
      filters?: ReviewFilter
    }) => api<{ results: ReviewApplyResult[] }>('/reviews/reject', { method: 'POST', json: body }),
    onSuccess: () => invalidate(qc),
  })
}

export function useUndoReviewActions() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (entries: { run_id: number; action_id: number }[]) => {
      for (const entry of entries) {
        await api(`/feed-reviews/${entry.run_id}/actions/${entry.action_id}/undo`, {
          method: 'POST',
          json: {},
        })
      }
    },
    onSuccess: () => invalidate(qc),
  })
}

export function useReviewRestore() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (itemId: number) =>
      api<ReviewItem>(`/reviews/items/${itemId}/restore`, { method: 'POST', json: {} }),
    onSuccess: () => invalidate(qc),
  })
}
