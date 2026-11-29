// LLM providers, commands and generations (specs 015, 055).

export type LlmProtocol = 'anthropic' | 'openai'
export type CommandKind =
  | 'prompt'
  | 'cover_letter'
  | 'tailor'
  | 'interview'
  | 'analyst'
  | 'metadata'
  | 'feed_review'
export type ContextBlock = 'vacancy' | 'resume' | 'draft' | 'profile-extra'
export type LetterLang = 'auto' | 'ru' | 'en'

export interface LlmProviderModel {
  id: string
  name: string
  pdf_input: boolean | null
  context: number | null
  reasoning: boolean | null
}

export interface LlmProvider {
  id: string
  name: string
  protocol: LlmProtocol
  base_url: string | null
  api_key_env: string | null
  pdf_input: boolean
  /** Request-body defaults for every command of the provider. */
  params: Record<string, unknown>
  models: LlmProviderModel[]
}

export interface LlmStep {
  prompt: string | null
  model: string | null
  params: Record<string, unknown>
}

export interface LlmCommand {
  id: string
  name: string
  description: string
  kind: CommandKind
  enabled: boolean
  /** null — the default for the kind: shown in `/` for `prompt`, hidden for feature commands. */
  in_chat: boolean | null
  provider: string | null
  model: string | null
  params: Record<string, unknown>
  prompt: string | null
  context: ContextBlock[]
  history: boolean
  lang: LetterLang
  steps: Record<string, LlmStep>
  review: import('./feedReview').FeedReviewSettings | null
}

export interface LlmChatTarget {
  provider: string
  model: string
}

export interface LlmDefaults {
  chat: LlmChatTarget | null
  cover_letter: string | null
  tailor: string | null
  interview: string | null
  analyst: string | null
  metadata: string | null
}

export interface LlmLimits {
  history_chars: number
  vacancy_chars: number
  resume_chars: number
  draft_chars: number
}

export interface LlmConfig {
  providers: LlmProvider[]
  commands: LlmCommand[]
  defaults: LlmDefaults
  limits: LlmLimits
  errors: string[]
  warnings: string[]
  version: string
  keys: Record<string, LlmKeyStatus>
  known_params: Record<LlmProtocol, string[]>
}

export interface LlmConfigWrite {
  providers: LlmProvider[]
  commands: LlmCommand[]
  defaults: LlmDefaults
  limits: LlmLimits
  version: string
}

export interface LlmKeyStatus {
  set: boolean
  last4: string | null
  source: 'settings' | 'env' | null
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
  command_id: string | null
  /** A row made before spec 055. */
  preset_id: string | null
  prompt_id: string | null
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

export type GenerationSort =
  | 'date'
  | 'vacancy'
  | 'command'
  | 'tokens'
  | 'duration'
  | 'status'
  | 'rating'

export interface GenerationFilters {
  vacancy_id?: number
  command_id?: string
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
  command_id: string | null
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
