// Sources, runs, settings, exclusions.

export interface RunOut {
  id: number
  source_id: string
  batch_id: string
  trigger: string
  status: 'queued' | 'running' | 'success' | 'partial' | 'failed'
  requested_at: string
  started_at: string | null
  finished_at: string | null
  fetched: number
  matched: number
  created: number
  updated: number
  skipped: number
  hidden_language: number // new ones hidden / excluded for the language (spec 030 §7, §8)
  deleted_language: number
  error: string | null
  vacancy_id: number | null // a one-vacancy refresh; the vacancy added by a link (spec 023)
  interrupted_at: string | null // spec 040: the process died mid-run
  recovery_of_id: number | null // spec 040: the recovery run of an interrupted one
}

export interface SourceOut {
  has_connector: boolean
  id: string
  name: string
  platform: string
  enabled: boolean
  in_config: boolean
  schedule: string | null
  url: string | null
  search_urls: { label: string; url: string }[]
  total: number
  new_count: number
  last_run: RunOut | null
  running: boolean
}

export interface EnqueueResult {
  batch_id: string
  queued: string[]
  busy: string[]
}

export interface ExclusionOut {
  id: number
  source_id: string
  external_id: string
  title: string
  company: string | null
  url: string | null
  deleted_at: string
  reason: 'manual' | 'language' // spec 030 §8
}

export interface ExclusionPage {
  items: ExclusionOut[]
  total: number
}

export type SettingsDocument = Record<string, unknown> & {
  keywords?: string[]
  sources?: SourceDocument[]
  collection?: CollectionDocument
}

export type CollectionDocument = Record<string, unknown> & {
  scheduled?: boolean
  recheck_interval?: string
  recheck_sets?: number[]
  archive_misses?: number
}

export type SourceDocument = Record<string, unknown> & {
  id: string
  platform: string
  /** Consecutive misses before the vacancy is archived; empty — the common setting. */
  archive_misses?: number
}

/** A config file besides settings.yaml, as text — the YAML tab of the settings (spec 001 §8.5). */
export interface YamlFile {
  name: 'llm' | 'prompts' | 'skills' | 'specializations' | 'places'
  path: string
  raw: string
  version: string
  /** The file's own errors: the last valid version is in use. */
  errors: string[]
}

export interface SettingsOut {
  document: SettingsDocument
  effective: Record<string, any>
  raw: string
  path: string
  version: string
  warnings: string[]
}

export interface Area {
  id: string
  name: string
  areas: Area[]
}
