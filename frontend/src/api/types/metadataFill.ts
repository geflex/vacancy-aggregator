// Filling a vacancy's metadata by one LLM call (spec 047 §7).

import type { Metadata } from './vacancies'

export type MetadataStep = 'fill'

/** A preset of the fill: one model and the prompt of the step (empty — the built-in one). */
export interface MetadataPreset {
  id: string
  name: string
  provider: string
  model: string
  params: Record<string, unknown>
  prompts: Partial<Record<MetadataStep, string>>
}

/** One proposal: «было → стало» with the current value's origin and the model's reason. */
export interface FillField {
  field: string
  before: unknown
  before_origin: string | null
  after: unknown
  reason: string
}

export interface FillResult {
  fields: FillField[]
  preset_id: string
  provider_id: string
  model: string
  input_tokens: number
  output_tokens: number
  duration_ms: number
  warnings: string[]
}

export interface FillApplied {
  applied: string[]
  skipped_manual: string[]
  warnings: string[]
  metadata: Metadata
  metadata_origin: Record<string, string>
  filled_previous: Record<string, unknown>
}

export interface FillReset {
  field: string
  metadata: Metadata
  metadata_origin: Record<string, string>
  filled_previous: Record<string, unknown>
}
