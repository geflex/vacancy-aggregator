import { useSkills } from '../api/hooks'
import { SKILL_FLAGS, type CvSkillOptions, type SkillEntry } from '../api/types'

/** Case and repeated spaces ignored, as in the registry (spec 007 §2). */
export const skillKey = (s: string) => s.trim().split(/\s+/).join(' ').toLowerCase()

/** A registry item without the vacancy count. */
export const skillEntry = ({ name, synonyms, not_skill }: SkillEntry): SkillEntry =>
  ({ name, synonyms, not_skill })

/** Names and plain synonyms the registry knows (null while loading). */
export function useKnownSkillNames(): Set<string> | null {
  const skills = useSkills().data?.skills
  if (!skills) return null
  return new Set(skills.flatMap((s) => [s.name, ...s.synonyms.filter((x) => !x.startsWith('/'))]).map(skillKey))
}

type Options = Record<string, CvSkillOptions> | undefined

/** The key of `skill` in an options map, as spelled there. */
export const optionKey = (map: Options, skill: string) => Object.keys(map ?? {}).find((k) => skillKey(k) === skillKey(skill))

/** Options of a skill over several maps, later ones win field by field (spec 018 §2). */
export function skillOptions(skill: string, ...maps: Options[]): CvSkillOptions {
  const out: CvSkillOptions = {}
  for (const map of maps) {
    const own = map?.[optionKey(map, skill) ?? '']
    for (const [k, v] of Object.entries(own ?? {})) if (v !== undefined && v !== null) Object.assign(out, { [k]: v })
  }
  return out
}

/** The shown name: the alias if any (spec 018 §3.3). */
export const shownName = (skill: string, options: CvSkillOptions) => options.alias?.trim() || skill

export const isSet = (o: CvSkillOptions) => SKILL_FLAGS.some((f) => o[f]) || !!o.alias?.trim()
