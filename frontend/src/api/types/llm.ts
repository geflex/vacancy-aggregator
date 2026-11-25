// LLM cover letters and generations (spec 015).

import type { AnalystPreset, AnalystStep } from './analyst'
import type { InterviewPreset, InterviewStep } from './interview'
import type { TailorPreset, TailorStep } from './cvTailorLlm'
import type { MetadataPreset, MetadataStep } from './metadataFill'

export type LlmProtocol = 'anthropic' | 'openai'

export interface LlmProvider {
  id: string
  name: string
  protocol: LlmProtocol
  base_url: string | null
  api_key_env: string | null
  pdf_input: boolean
}

export interface LlmPreset {
  id: string
  name: string
  provider: string
  model: string
  /** Request-body fields as the provider's API names them; sent as is, null — not sent. */
  params: Record<string, unknown>
  system_prompt: string
  /** null — the provider's flag. */
  pdf_input: boolean | null
}

export interface LlmKeyStatus {
  set: boolean
  last4: string | null
  source: 'settings' | 'env' | null
}

export interface LlmConfig {
  providers: LlmProvider[]
  presets: LlmPreset[]
  default_preset: string | null
  errors: string[]
  version: string
  keys: Record<string, LlmKeyStatus>
  known_params: Record<LlmProtocol, string[]>
  default_system_prompt: string
  analyst_presets: AnalystPreset[]
  default_analyst_preset: string | null
  /** The built-in prompt of each analyst step. */
  default_analyst_prompts: Record<AnalystStep, string>
  interview_presets: InterviewPreset[]
  default_interview_preset: string | null
  /** The built-in prompt of each interview step. */
  default_interview_prompts: Record<InterviewStep, string>
  tailor_presets: TailorPreset[]
  default_tailor_preset: string | null
  /** The built-in prompt of the tailoring step. */
  default_tailor_prompts: Record<TailorStep, string>
  metadata_presets: MetadataPreset[]
  default_metadata_preset: string | null
  /** The built-in prompt of the fill step. */
  default_metadata_prompts: Record<MetadataStep, string>
}

export type GenerationStatus = 'running' | 'done' | 'stopped' | 'error'

export interface Generation {
  id: number
  created_at: string
  vacancy_id: number | null
  vacancy_title: string | null
  cv_variant_id: number | null
  resume_mode: 'variant' | 'text' | 'pdf'
  resume_filename: string | null
  preset_id: string | null
  provider_id: string
  protocol: LlmProtocol
  model: string
  params: Record<string, unknown>
  lang: 'ru' | 'en'
  output: string
  status: GenerationStatus
  error: string | null
  input_tokens: number | null
  output_tokens: number | null
  duration_ms: number | null
  rating: number | null
  note: string
  applied: boolean
}

export interface GenerationDetail extends Generation {
  system_prompt: string
  user_prompt: string
  resume_sha256: string | null
}

export interface GenerationsPage {
  items: Generation[]
  total: number
}

export type GenerationSort = 'date' | 'vacancy' | 'preset' | 'tokens' | 'duration' | 'status' | 'rating'

export interface GenerationFilters {
  vacancy_id?: number
  preset_id?: string
  provider_id?: string
  model?: string
  status?: string
  min_rating?: number
  applied?: boolean
  sort?: GenerationSort
  order?: 'asc' | 'desc' // the column's first direction if not set
  limit?: number
  offset?: number
}

export interface GenerationSummaryRow {
  preset_id: string | null
  provider_id: string
  model: string
  count: number
  rated: number
  avg_rating: number | null
  avg_input_tokens: number | null
  avg_output_tokens: number | null
  avg_duration_ms: number | null
  applied: number
  errors: number
}
