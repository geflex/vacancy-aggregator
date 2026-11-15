import type { InterviewMode, InterviewStatusName, InterviewUsage, ProfileContext } from '../api/types'
import type { ColumnKind, ColumnSort, SortDir } from './tableSort'

export const MODE_LABELS: Record<InterviewMode, string> = { train: 'Тренировка', exam: 'Экзамен' }

export const MODE_HINTS: Record<InterviewMode, string> = {
  train: 'Оценка, разбор и эталон — сразу после каждого ответа',
  exam: 'Сразу следующий вопрос; оценки и разбор — в итоге',
}

export const PROFILE_LABELS: Record<ProfileContext, string> = { none: 'Не передавать', years: 'Годы', full: 'Годы и опыт' }

export const PROFILE_HINTS: Record<ProfileContext, string> = {
  none: 'Модель видит только вакансию; опыт из резюме влияет лишь на стартовую сложность',
  years: 'Модель получит годы по каждой теме: «PostgreSQL: 3 года»',
  full: 'Модель получит годы, компании со стеком темы и достижения с этим навыком — это данные резюме у провайдера LLM',
}

export const STATUS: Record<InterviewStatusName, { label: string; color: string }> = {
  active: { label: 'идёт', color: 'blue' },
  done: { label: 'завершена', color: 'green' },
  stopped: { label: 'завершена досрочно', color: 'teal' },
  abandoned: { label: 'брошена', color: 'gray' },
}

export const STEP_LABELS: Record<string, string> = {
  plan: 'Выбираю темы…',
  ask: 'Формулирую вопрос…',
  grade: 'Оцениваю ответ…',
  dont_know: 'Готовлю объяснение…',
}

export const SCORE_LABELS = ['неверно', 'обрывки', 'частично', 'почти полно', 'полно']

/** A score 0–4 as a colour: red → green. */
export function scoreColor(score: number | null): string {
  if (score === null) return 'gray'
  return ['red', 'orange', 'yellow', 'lime', 'green'][Math.max(0, Math.min(4, Math.round(score)))]
}

export const formatScore = (score: number | null) =>
  score === null ? '—' : score.toLocaleString('ru-RU', { maximumFractionDigits: 1 })

/** «●●●○○» — the difficulty 1–5. */
export const dots = (difficulty: number) => '●'.repeat(difficulty) + '○'.repeat(Math.max(0, 5 - difficulty))

export const firstDir = (kind: ColumnKind): SortDir => (kind === 'text' ? 'asc' : 'desc')

/** Rows sorted on the client by one column; empty values go last either way. */
export function sortRows<T, K extends string>(rows: T[], sort: ColumnSort<K>, keys: Record<K, (row: T) => string | number | null>): T[] {
  const key = keys[sort.by]
  const sign = sort.dir === 'asc' ? 1 : -1
  return [...rows].sort((a, b) => {
    const x = key(a)
    const y = key(b)
    if (x === null || y === null) return (x === null ? 1 : 0) - (y === null ? 1 : 0)
    return sign * (typeof x === 'string' ? x.localeCompare(String(y), 'ru') : x - (y as number))
  })
}

/** A step's usage (spec 026 §7.1). */
export type Usage = InterviewUsage

export const USAGE_STEP_LABELS: Record<string, string> = { ask: 'Вопрос', grade: 'Оценка', dont_know: 'Эталон' }

export const formatTokens = (n: number) => n.toLocaleString('ru-RU')

/** «3,2 с», «2 мин 10 с». */
export function formatMs(ms: number): string {
  if (ms < 60_000) return `${(ms / 1000).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} с`
  const s = Math.round(ms / 1000)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  return [h ? `${h} ч` : '', m ? `${m} мин` : '', s % 60 ? `${s % 60} с` : ''].filter(Boolean).join(' ')
}

/** The steps summed; `ms`/`tries` — null when some step has none (a session before §7.1). */
export function usageTotal(usage: Record<string, Usage>): { input: number; output: number; ms: number | null; tries: number | null } {
  const steps = Object.values(usage)
  const sum = (k: 'ms' | 'tries') => (steps.every((u) => u[k] !== undefined) ? steps.reduce((a, u) => a + (u[k] ?? 0), 0) : null)
  return {
    input: steps.reduce((a, u) => a + u.input, 0),
    output: steps.reduce((a, u) => a + u.output, 0),
    ms: steps.length ? sum('ms') : null,
    tries: steps.length ? sum('tries') : null,
  }
}
