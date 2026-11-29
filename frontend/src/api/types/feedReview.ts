// Feed review runs (spec 052).

import type { FeedFilters } from './vacancies'

export interface FeedReviewConfirm {
  hide: boolean
  priority: boolean
  notes: boolean
  delete: boolean
  metadata: boolean
}

export interface FeedReviewSettings {
  max_items: number
  skip_reviewed: boolean
  no_tailor_platforms: string[]
  confirm: FeedReviewConfirm
}

export interface FeedReviewAction {
  id: number
  kind: 'hide' | 'priority' | 'note' | 'delete' | 'metadata' | 'note_skipped'
  payload: Record<string, unknown>
  before: Record<string, unknown> | null
  status: 'pending' | 'applied' | 'rejected' | 'failed' | 'stale'
  auto: boolean
  error: string | null
  applied_at: string | null
}

export interface FeedReviewTarget {
  vacancy_id: number
  reason: 'hh' | 'contacts' | 'canonical' | 'manual'
  title: string
  source_id: string
  source_name: string
  platform: string
  url: string | null
  contacts: string[]
}

export interface FeedReviewSnapshot {
  position_id: number
  title: string
  company: string | null
  source_id: string
  source_name: string
  platform: string
  url: string | null
  snippet: string
  priority: number | null
  notes: string
  metadata: Record<string, unknown>
  metadata_origins: Record<string, string>
  contacts: string[]
  target: FeedReviewTarget | null
  members: {
    id: number
    source_id: string
    source_name: string
    platform: string
    title: string
    url: string | null
    published_at: string | null
    contacts: string[]
  }[]
  skip_reason?: string
}

export interface FeedReviewItem {
  id: number
  position_id: number
  target_vacancy_id: number | null
  target_reason: string
  snapshot: FeedReviewSnapshot
  state: string
  waiting_for: string | null
  waiting_ref: Record<string, unknown> | null
  triage: Record<string, unknown> | null
  decision: Record<string, unknown> | null
  cv_variant_id: number | null
  adaptation_id: number | null
  generation_id: number | null
  error: string | null
  input_tokens: number | null
  output_tokens: number | null
  cached_input_tokens: number | null
  created_at: string
  updated_at: string
  actions: FeedReviewAction[]
}

export interface FeedReviewItemDetail extends FeedReviewItem {
  system_prompt: string | null
  context: Record<string, unknown> | null
}

export interface FeedReviewRun {
  id: number
  thread_id: number
  command_id: string
  status: 'queued' | 'running' | 'awaiting_user' | 'done' | 'stopped' | 'failed' | 'interrupted'
  filters: Record<string, unknown>
  settings: FeedReviewSettings
  model: Record<string, unknown>
  counts: {
    total?: number
    processed?: number
    decided?: number
    triaged?: number
    keep?: number
    hide?: number
    junk?: number
    skipped?: number
    errors?: number
    applied?: number
    pending?: number
  }
  error: string | null
  input_tokens: number | null
  output_tokens: number | null
  cached_input_tokens: number | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface FeedReviewStartOut {
  run: FeedReviewRun
  thread_id: number
  counts: Record<string, number>
  limited: number
  skipped_reviewed: number
  skipped_pending: number
}

export interface FeedReviewStart {
  filters: FeedFilters
  sort: string
  order: 'asc' | 'desc'
}

export interface FeedReviewApplyResult {
  action_id: number
  status: string
  error: string | null
}
