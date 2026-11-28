// The user's memory and extra profile facts (spec 053 §6).

export interface LlmContextUsage {
  chats: boolean
  cover_letter: boolean
  tailor: boolean
  interview: boolean
}

export interface LlmContextLimits {
  memory_chars: number
  profile_extra_chars: number
}

export interface LlmContext {
  memory: string
  memory_enabled: boolean
  profile_extra: string
  usage: LlmContextUsage
  version: number
  updated_at: string | null
  limits: LlmContextLimits
}

export interface LlmContextWrite {
  memory: string
  memory_enabled: boolean
  profile_extra: string
  usage: LlmContextUsage
  version: number
}

/** What of a document went to a chat request (spec 053 §3.5). */
export interface LlmContextUsed {
  included: boolean
  chars: number
  truncated: boolean
}
