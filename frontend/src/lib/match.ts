import type { SkillMatch } from '../api/types'

/** The colour of a skill match score (spec 011 §6.3). */
export const matchColor = (score: number) => (score >= 80 ? 'green' : score >= 50 ? 'yellow' : 'red')

/** What the score lacks: missing required skills and skills with fewer years than asked. */
export function matchHint(match: SkillMatch): string {
  const lines = [
    match.missing.length ? `Нет: ${match.missing.join(', ')}` : null,
    match.short.length ? `Мало лет: ${match.short.map((s) => `${s.name} (${s.years} из ${s.min_years})`).join(', ')}` : null,
  ].filter(Boolean)
  return lines.length ? lines.join('\n') : 'Все навыки есть'
}

/** A vacancy page's link with the feed's «Ранжировать по» (spec 011 §6.6, B72). */
export function vacancyLink(id: number, rank?: { rank_by?: number; rank_document?: number }): string {
  const params = new URLSearchParams()
  if (rank?.rank_document != null) params.set('rank_document', String(rank.rank_document))
  else if (rank?.rank_by != null) params.set('rank_by', String(rank.rank_by))
  const query = params.toString()
  return `/vacancies/${id}${query ? `?${query}` : ''}`
}
