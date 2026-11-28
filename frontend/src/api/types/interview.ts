// Interview preparation (spec 026).

export type InterviewStep = 'ask' | 'grade' | 'dont_know'

/** A preset of the interview preparation (spec 026 §9): one model, a prompt per step. */
export interface InterviewPreset {
  id: string
  name: string
  provider: string
  model: string
  params: Record<string, unknown>
  prompts: Partial<Record<InterviewStep, string>>
}

export type InterviewMode = 'train' | 'exam'

export type ProfileContext = 'none' | 'years' | 'full'

export type InterviewStatusName = 'active' | 'done' | 'stopped' | 'abandoned'

/** Where the session's graph is: not started, waiting for an answer, a step to finish, over. */
export type InterviewGraphState = 'new' | 'waiting' | 'pending' | 'finished'

export interface InterviewStatus {
  available: boolean
  reason: string | null
  presets: { id: string; title: string }[]
  default_preset: string | null
  questions: number
  mode: InterviewMode
  profile_context: ProfileContext
  due_topics: number
}

export interface InterviewPlannedTopic {
  topic: string
  weight: number
  difficulty: number
  due: boolean
  weak: boolean
  in_vacancy: boolean
}

export interface InterviewVacancyPlan {
  vacancy_id: number
  title: string
  seniority: string | null
  topics: InterviewPlannedTopic[]
}

export interface InterviewCreate {
  vacancy_id: number | null
  topics?: string[]
  questions?: number
  mode?: InterviewMode
  profile_context?: ProfileContext
  preset_id?: string | null
  /** The user's wishes from the chat (spec 045 §7.4). */
  note?: string | null
}

/** A step's usage (spec 026 §7.1): tokens, the time of its model calls in ms and the calls;
 * a session's steps before §7.1 have no `ms`/`tries`. */
export interface InterviewUsage { input: number; output: number; ms?: number; tries?: number }

export interface InterviewAnswer {
  id: number
  n: number
  topic: string
  subtopic: string
  difficulty: number
  question: string
  /** null — «Не знаю» (or no answer yet, then `answered_at` is null too). */
  answer: string | null
  score: number | null
  correct: string
  missing: string[]
  reference: string
  asked_at: string
  answered_at: string | null
  wrong_grade: boolean
  wrong_comment: string
  /** {ask, grade | dont_know}; null — asked before §7.1. */
  usage: Record<string, InterviewUsage> | null
}

export interface InterviewSessionSummary {
  id: number
  created_at: string
  finished_at: string | null
  kind: 'vacancy' | 'review'
  vacancy_id: number | null
  vacancy_title: string
  mode: InterviewMode
  questions: number
  answered: number
  avg_score: number | null
  status: InterviewStatusName
  model: string
  /** The chosen topics' names in the plan's order. */
  topics: string[]
  /** Usage by step, every call of the session (§7.1). */
  tokens: Record<string, InterviewUsage>
}

export interface InterviewSummaryTopic {
  topic: string
  answers: number
  avg_score: number | null
  difficulty: number
  dont_know: number
  unlearned: boolean
  box: number | null
  due_at: string | null
}

export interface InterviewSessionTopic { topic: string; weight: number; difficulty: number; due: boolean }

export interface InterviewSession extends Omit<InterviewSessionSummary, 'topics'> {
  profile_context: ProfileContext
  preset_id: string | null
  topics: InterviewSessionTopic[]
  context: {
    vacancy?: string | null
    experience?: Record<string, string>
    history?: Record<string, string[]>
    memory?: string | null
    profile_extra?: string | null
  }
  prompts: Record<string, string>
  summary: { topics: InterviewSummaryTopic[]; reason: string | null } | null
  state: InterviewGraphState
  answers: InterviewAnswer[]
}

/** A question on a topic with its session (spec 026 §8.5); an exam still going — without grades. */
export interface InterviewTopicAnswer extends InterviewAnswer {
  session: Pick<InterviewSessionSummary, 'id' | 'created_at' | 'kind' | 'vacancy_id' | 'vacancy_title' | 'mode' | 'status'>
}

export interface InterviewTopic {
  topic: string
  answers: number
  dont_know: number
  avg_score: number
  weakness: number
  weak: boolean
  unlearned: boolean
  last_difficulty: number
  box: number
  due_at: string
  due: boolean
}

export interface InterviewAskedQuestion {
  n: number
  topic: string
  subtopic: string
  difficulty: number
  question: string
  score: number | null
}

export interface InterviewGrade {
  n: number
  answer: string | null
  score: number
  correct: string
  missing: string[]
  reference: string
}

/** A line of the NDJSON stream of a session's step (spec 026 plan §3). */
export type InterviewEvent =
  | { session_id: number }
  | { step: string; topic?: string }
  | { question: InterviewAskedQuestion }
  | { grade: InterviewGrade }
  | { waiting: number }
  | { summary: InterviewSession['summary']; status: InterviewStatusName }
  | { error: string; state?: InterviewGraphState }
  | { done: true; state: InterviewGraphState; status: InterviewStatusName }
