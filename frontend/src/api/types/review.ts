// The decisions queue (spec 054).

import type { FeedReviewAction, FeedReviewSnapshot } from './feedReview'
import type { VacancyItem } from './vacancies'

export type ReviewOutcome = 'awaiting' | 'applied' | 'rejected' | 'pause' | 'error' | 'skipped'
export type ReviewDecisionKind =
  | 'delete'
  | 'hide'
  | 'high'
  | 'medium'
  | 'low'
  | 'metadata'
  | 'note'
  | 'none'
export type ReviewStatus = 'awaiting' | 'applied' | 'rejected' | 'all'
export type ReviewDecisionFilter = 'any' | ReviewDecisionKind
export type ReviewSort = 'published' | 'last_published' | 'first_seen' | 'match'

export interface ReviewRunRef {
  id: number
  thread_id: number
  title: string
}

export interface ReviewItem {
  id: number
  run: ReviewRunRef
  position_id: number
  target_vacancy_id: number | null
  outcome: ReviewOutcome
  decision_kind: ReviewDecisionKind
  snapshot: FeedReviewSnapshot
  notes: string
  priority: number | null
  decision: Record<string, unknown> | null
  triage: Record<string, unknown> | null
  state: string
  waiting_for: string | null
  waiting_ref: Record<string, unknown> | null
  cv_variant_id: number | null
  adaptation_id: number | null
  generation_id: number | null
  error: string | null
  created_at: string
  updated_at: string
  actions: FeedReviewAction[]
  vacancy: VacancyItem | null
  tailor_allowed: boolean
}

export interface ReviewSummary {
  total: number
  awaiting: number
  applied: number
  rejected: number
  other: number
}

export interface ReviewRunFacet {
  id: number
  thread_id: number
  title: string
  count: number
}

export interface ReviewFacets {
  status: Record<string, number>
  decisions: Record<string, number>
  runs: ReviewRunFacet[]
  summary: ReviewSummary
  pending: Record<string, number>
  total: number
}

export interface ReviewActiveRun {
  id: number
  title: string
  status: string
  counts: Record<string, number>
}

export interface ReviewList {
  items: ReviewItem[]
  facets: ReviewFacets
  total: number
  active_runs: ReviewActiveRun[]
}

export interface ReviewQuery {
  status?: ReviewStatus
  decision?: ReviewDecisionFilter
  run_id?: number
  sort?: ReviewSort
  prio?: boolean
  order?: 'desc' | 'asc'
  limit?: number
  offset?: number
}

export interface ReviewFilter {
  status: ReviewStatus
  decision: ReviewDecisionFilter
  run_id?: number
}

export interface ReviewApplyResult {
  action_id: number
  status: string
  error: string | null
}
