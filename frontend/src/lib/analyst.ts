import type { AnalystAttempt, AnalystEvent, AnalystResult, AnalystRun, AnalystRunStatus } from '../api/types'

/** A run as the page shows it: live from the stream or a saved one from the journal. */
export interface RunView {
  id: number | null
  question: string
  status: AnalystRunStatus
  step: string | null
  attempts: AnalystAttempt[]
  result: AnalystResult | null
  sql: string | null
  answer: string
  /** Why there is no answer: the model's refusal, the attempts or the budget ran out. */
  noAnswer: string | null
  error: string | null
  tokens: number | null
  durationMs: number | null
  wrong: boolean
}

export const startView = (question: string): RunView => ({
  id: null,
  question,
  status: 'running',
  step: null,
  attempts: [],
  result: null,
  sql: null,
  answer: '',
  noAnswer: null,
  error: null,
  tokens: null,
  durationMs: null,
  wrong: false,
})

export function applyEvent(view: RunView, e: AnalystEvent): RunView {
  if ('run_id' in e) return { ...view, id: e.run_id }
  if ('step' in e) return { ...view, step: e.step }
  if ('attempt' in e) return { ...view, attempts: [...view.attempts, e.attempt] }
  if ('no_answer' in e) return { ...view, noAnswer: e.no_answer, result: e.result, sql: e.sql }
  if ('answer' in e) return { ...view, answer: e.answer, result: e.result, sql: e.sql }
  if ('done' in e) return { ...view, status: e.status, step: null, tokens: e.tokens.input + e.tokens.output, durationMs: e.duration_ms }
  if ('error' in e) return { ...view, status: 'error', error: e.error, step: null }
  return view
}

export const viewOf = (run: AnalystRun): RunView => ({
  id: run.id,
  question: run.question,
  status: run.status,
  step: null,
  attempts: run.attempts,
  result: run.result,
  sql: run.sql,
  answer: run.status === 'done' ? run.answer : '',
  noAnswer: run.status === 'no_answer' ? run.answer : null,
  error: run.error,
  tokens: run.input_tokens === null ? null : run.input_tokens + (run.output_tokens ?? 0),
  durationMs: run.duration_ms,
  wrong: run.wrong,
})

export const STEP_LABELS: Record<string, string> = {
  schema: 'Смотрю, что есть в базе…',
  generate_sql: 'Пишу запрос…',
  execute: 'Выполняю запрос…',
  answer: 'Формулирую ответ…',
}

export const RUN_STATUS: Record<AnalystRunStatus, { label: string; color: string }> = {
  running: { label: 'идёт', color: 'blue' },
  done: { label: 'ответ', color: 'green' },
  no_answer: { label: 'без ответа', color: 'yellow' },
  stopped: { label: 'остановлен', color: 'gray' },
  error: { label: 'ошибка', color: 'red' },
}

export const plural = (n: number, one: string, few: string, many: string) => {
  const mod10 = n % 10
  const mod100 = n % 100
  if (mod10 === 1 && mod100 !== 11) return one
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few
  return many
}

/** «2 попытки · 1 240 токенов · 4,1 с» — the run folded into one line (spec 025 §7.1). */
export function runLine(view: RunView): string {
  const n = view.attempts.length
  const parts = [`${n} ${plural(n, 'попытка', 'попытки', 'попыток')}`]
  if (view.tokens !== null) parts.push(`${view.tokens.toLocaleString('ru-RU')} ${plural(view.tokens, 'токен', 'токена', 'токенов')}`)
  if (view.durationMs !== null) parts.push(`${(view.durationMs / 1000).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} с`)
  return parts.join(' · ')
}
