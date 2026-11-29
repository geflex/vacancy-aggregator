// Vacancy chat and the cover letter draft (specs 045, 046, 052).

import type { LlmContextUsed } from './llmContext'
import type { ContextBlock, LlmCommand, LlmLimits } from './llm'

export type { CommandKind, ContextBlock, LetterLang } from './llm'
export type ChatCommand = LlmCommand

export interface ChatCommandOut extends LlmCommand {
  unavailable: string | null
}

export type ChatLimits = LlmLimits

export interface ChatConfig {
  commands: ChatCommandOut[]
  limits: ChatLimits
  default_provider: string | null
  default_model: string | null
  errors: string[]
  warnings: string[]
  version: string
  default_prompt: string
}

export type ChatRole = 'user' | 'assistant' | 'note'
export type ChatKind = 'text' | 'clear' | 'help' | 'cover_letter' | 'tailor' | 'interview' | 'feed_review' | 'memory' | 'profile_extra'
export type ChatStatus = 'done' | 'running' | 'stopped' | 'error'

export interface ChatMessage {
  id: number
  parent_id: number | null
  role: ChatRole
  kind: ChatKind
  content: string
  command_id: string | null
  status: ChatStatus
  error: string | null
  preset_id: string | null
  provider_id: string | null
  model: string | null
  input_tokens: number | null
  output_tokens: number | null
  duration_ms: number | null
  created_at: string
  artifact: Record<string, unknown> | null
  siblings: number[]
  sibling_index: number
  sibling_count: number
}

export interface ChatMessageDetail extends ChatMessage {
  params: Record<string, unknown>
  system_prompt: string
  context: {
    blocks?: ContextBlock[]
    history_sent?: number
    history_dropped?: number
    memory?: LlmContextUsed
    profile_extra?: LlmContextUsed
  }
}

export interface Chat {
  id: number
  vacancy_id: number | null
  /** The vacancy a general chat puts into its context (spec 051); null for a chat of a vacancy. */
  context_vacancy_id: number | null
  title: string
  /** The chat's own vacancy title; null for a general chat (issue #211). */
  vacancy_title: string | null
  cv_variant_id: number | null
  provider_id: string | null
  model: string | null
  /** A chat made before spec 055. */
  preset_id: string | null
  created_at: string
  updated_at: string
  message_count: number
  last_message: string | null
  /** The newest message's time; null while the chat is empty (issue #206). */
  last_message_at: string | null
}

export interface ChatDetail extends Chat {
  context_vacancy_title: string | null
  messages: ChatMessage[]
}

/** One NDJSON line of a send / regenerate (spec 045 §9). */
export type ChatEvent =
  | { user_message: ChatMessage }
  | { assistant_message_id: number }
  | { open: 'memory' | 'profile-extra'; seed: string }
  | { delta: string }
  | { status: string }
  | { done: true; message: ChatMessage; usage?: { input_tokens: number | null; output_tokens: number | null } }
  | { error: string; message?: ChatMessage }

export interface Draft {
  text: string
  lang: 'ru' | 'en'
  cv_variant_id: number | null
  source: 'manual' | 'generation' | 'chat'
  generation_id: number | null
  updated_at: string
}

export interface DraftSaved {
  draft: Draft | null
  message: ChatMessage
}
