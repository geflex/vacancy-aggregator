// The analyst (spec 025).

export type AnalystStep = 'generate_sql' | 'answer'

/** A preset of the analyst (spec 025 §6): a system prompt per step, empty — the built-in one. */
export interface AnalystPreset {
  id: string
  name: string
  provider: string
  model: string
  params: Record<string, unknown>
  prompts: Partial<Record<AnalystStep, string>>
}

export interface AnalystStatus {
  available: boolean
  /** What to set up when it is not available. */
  reason: string | null
  presets: { id: string; title: string }[]
  default_preset: string | null
}

export interface AnalystAttempt {
  n: number
  sql: string | null
  reasoning: string
  error: string | null
  rows: number | null
  empty: boolean
}

/** A lookup in a dictionary (spec 025 §4.2); `before_attempt` — the attempt it came before. */
export interface AnalystLookup {
  n: number
  before_attempt: number
  dictionary: string
  query: string
  /** Matched values, before the limit; null — the lookup failed. */
  total: number | null
  columns: string[]
  rows: unknown[][]
  error: string | null
}

export interface AnalystResult {
  columns: string[]
  rows: unknown[][]
  /** There were more rows than the limit. */
  truncated: boolean
}

export type AnalystRunStatus = 'running' | 'done' | 'no_answer' | 'stopped' | 'error'

export interface AnalystRunSummary {
  id: number
  created_at: string
  question: string
  preset_id: string | null
  model: string
  status: AnalystRunStatus
  input_tokens: number | null
  output_tokens: number | null
  duration_ms: number | null
  wrong: boolean
}

export interface AnalystRun extends AnalystRunSummary {
  provider_id: string
  params: Record<string, unknown>
  prompts: Record<string, string>
  attempts: AnalystAttempt[]
  lookups: AnalystLookup[]
  sql: string | null
  /** The answer, or why there is none. */
  answer: string
  result: AnalystResult | null
  error: string | null
  tokens: Record<string, { input: number; output: number }>
  wrong_comment: string
}

export interface AnalystRunsPage {
  items: AnalystRunSummary[]
  next_before: number | null
}

/** One line of the run's NDJSON stream (spec 025 plan §3). */
export type AnalystEvent =
  | { run_id: number }
  | { step: 'schema' | 'generate_sql' | 'lookup' | 'execute' | 'answer'; n?: number }
  | { lookup: AnalystLookup }
  | { attempt: AnalystAttempt }
  | { result: AnalystResult | null; sql: string | null; answer: string }
  | { no_answer: string; result: AnalystResult | null; sql: string | null }
  | { done: true; status: AnalystRunStatus; tokens: { input: number; output: number }; duration_ms: number }
  | { error: string }
