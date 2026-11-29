// The resume tailoring to a vacancy (spec 037): generations, suggestions and decisions.

import type { CvVariantDetail } from './cv'

export type CvAdaptationStatus = 'running' | 'pending' | 'applied' | 'rejected' | 'error' | 'superseded'

export type CvSuggestionKind =
  | 'title'
  | 'about'
  | 'company_hide'
  | 'company_show'
  | 'position'
  | 'stack'
  | 'achievement_text'
  | 'achievement_wording'
  | 'achievement_hide'
  | 'achievement_show'
  | 'achievement_order'
  | 'skill_hide'
  | 'skill_show'
  | 'skill_order'
  | 'group_name'
  | 'group_hide'
  | 'group_show'
  | 'group_skills'
  | 'group_order'
  | 'group_new'
  | 'group_delete'

export type CvSuggestionStatus = 'pending' | 'applied' | 'rejected'

/** A stack or a group's composition: what was removed, what was added and the result. */
export interface CvSkillsChange {
  added: string[]
  removed: string[]
  /** The composition after the change; the previous one is in `before`. */
  skills?: string[]
}

export interface CvStateChange {
  state: 'shown' | 'hidden'
}

export interface CvNewGroup {
  name: string
  skills: string[]
  after: string | null
}

/** One edit of one element: what the model proposes and what the user decides (spec 037 §6). */
export interface CvSuggestion {
  id: string
  kind: CvSuggestionKind
  section: string
  /** The element by name: a company, the start of an achievement, a skill, a group. */
  ref: string
  /** What is done with it: «Переписать заголовок», «Скрыть компанию»… */
  target: string
  reason: string
  /** What to warn about before accepting: a removed skill hides achievements (009 §3.2). */
  note: string | null
  /** A string for a text, a list of names for an order, `CvSkillsChange`, `CvStateChange`,
   * `CvNewGroup`; null — there is no previous state (a new group). */
  before: unknown
  after: unknown
  status: CvSuggestionStatus
}

export interface CvAdaptationWarning {
  kind: string
  reason: string
}

export interface CvAdaptation {
  id: number
  created_at: string
  variant_id: number
  vacancy_id: number | null
  lang: string
  command_id: string | null
  /** An adaptation made before spec 055. */
  preset_id: string | null
  provider_id: string
  protocol: string
  model: string
  params: Record<string, unknown>
  base_hash: string
  status: CvAdaptationStatus
  error: string | null
  suggestions: CvSuggestion[]
  input_tokens: number | null
  output_tokens: number | null
  duration_ms: number | null
  decided_at: string | null
}

export interface CvAdaptationDetail extends CvAdaptation {
  system_prompt: string
  user_prompt: string
  warnings: CvAdaptationWarning[]
}

export interface CvAdaptationApplied {
  variant: CvVariantDetail
  adaptation: CvAdaptationDetail
}
