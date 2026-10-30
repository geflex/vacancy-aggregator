import { useSkills } from '../api/hooks'
import type { SkillEntry } from '../api/types'

/** Case and repeated spaces ignored, as in the registry (spec 007 §2). */
export const skillKey = (s: string) => s.trim().split(/\s+/).join(' ').toLowerCase()

/** A registry item without the vacancy count. */
export const skillEntry = ({ name, synonyms, not_skill, categories }: SkillEntry): SkillEntry =>
  ({ name, synonyms, not_skill, categories: categories ?? [] })

/** Names and plain synonyms the registry knows (null while loading). */
export function useKnownSkillNames(): Set<string> | null {
  const skills = useSkills().data?.skills
  if (!skills) return null
  return new Set(skills.flatMap((s) => [s.name, ...s.synonyms.filter((x) => !x.startsWith('/'))]).map(skillKey))
}
