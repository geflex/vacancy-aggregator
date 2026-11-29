import { useCatalog } from '../api/hooks'

export const STAGE_COLORS: Record<string, string> = { applied: 'blue', screening: 'cyan', technical: 'violet', final: 'grape', other: 'gray' }
export const OUTCOME_COLORS: Record<string, string> = { ignored: 'gray', rejected: 'red', offer: 'green' }

export function priorityColor(value: number): string {
  return value >= 5 ? 'red' : value >= 3 ? 'yellow' : value >= 2 ? 'orange' : 'blue'
}

/** Labels from the API catalog (spec 002 §2): one place for priority levels, stages, outcomes. */
export function useLabels() {
  const catalog = useCatalog().data
  const stage = (v: string) => catalog?.stages.find((s) => s.value === v)?.label ?? v
  const outcome = (v: string) => catalog?.outcomes.find((s) => s.value === v)?.label ?? v
  // A level without a label (e.g. 4, added in the API later) still reads as a priority.
  const priority = (v: number) => catalog?.priorities.find((p) => p.value === v)?.label ?? `уровень ${v}`
  return { catalog, stage, outcome, priority }
}
