import type {
  CvCategoryOverride,
  CvDirection,
  CvLevel,
  CvOverrides,
  CvProfileDocument,
  CvSkillCategory,
  CvSkillOptions,
  CvText,
} from '../api/types'
import { useCvProfile } from '../api/hooks'
import { LEVELS, isEmptyText, textOf } from './cv'
import { skillKey } from './skills'

/** Resume directions (spec 031), mirroring `cv/directions.py`: a direction is applied to the
 * profile, so the variant editor sees «the profile of its direction» as the profile. */

export const directionsOf = (profile: CvProfileDocument): CvDirection[] => profile.directions ?? []

/** The specializations of the profile's directions: options of the library filter and of a file's
 * direction (spec 031 §6.3); `extra` — values already stored, kept selectable. */
export function useDirectionNames(...extra: (string | null | undefined)[]): string[] {
  const profile = useCvProfile().data?.document
  const names = new Map<string, string>()
  for (const name of [...(profile ? directionsOf(profile).map((d) => d.specialization) : []), ...extra]) {
    if (name && !names.has(skillKey(name))) names.set(skillKey(name), name)
  }
  return [...names.values()]
}

export const baseDirection = (profile: CvProfileDocument): CvDirection | undefined => directionsOf(profile)[0]

/** The variant's direction id: its own or inherited (`effective`), else the base one. */
export const directionId = (profile: CvProfileDocument, effective: CvOverrides): string | undefined =>
  effective.direction ?? baseDirection(profile)?.id

export const findDirection = (profile: CvProfileDocument, id: string | undefined) =>
  directionsOf(profile).find((d) => d.id === id)

/** The spelling for `{direction}`: the own one, else the specialization's name. */
export const spelling = (d: CvDirection, lang: 'ru' | 'en') => textOf(d.title, lang) || d.specialization

/** Whether an additional direction has any differences. */
export const hasDiffs = (d: CvDirection) =>
  Object.keys(d.levels ?? {}).length > 0 || !isEmptyText(d.about ?? undefined) ||
  Object.keys(d.about_by_level ?? {}).length > 0 || Object.keys(d.skill_options ?? {}).length > 0 ||
  Object.keys(d.skill_categories ?? {}).length > 0 || (d.category_order?.length ?? 0) > 0

function mergeOptions(base: Record<string, CvSkillOptions>, over: Record<string, CvSkillOptions>) {
  const names = new Map(Object.keys(base).map((s) => [skillKey(s), s]))
  const out = new Map(Object.entries(base).map(([s, o]) => [skillKey(s), { ...o }]))
  for (const [skill, o] of Object.entries(over)) {
    const k = skillKey(skill)
    if (!names.has(k)) names.set(k, skill)
    const set = Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== null))
    out.set(k, { ...(out.get(k) ?? {}), ...set })
  }
  return Object.fromEntries([...out].map(([k, o]) => [names.get(k)!, o]))
}

function applySkills(base: string[], changes: Record<string, boolean> | undefined): string[] {
  const off = new Set(Object.entries(changes ?? {}).filter(([, on]) => !on).map(([k]) => skillKey(k)))
  const out = new Map<string, string>()
  for (const s of [...base, ...Object.entries(changes ?? {}).filter(([, on]) => on).map(([k]) => k)]) {
    if (!off.has(skillKey(s)) && !out.has(skillKey(s))) out.set(skillKey(s), s)
  }
  return [...out.values()]
}

/** The groups with a direction's overrides: a turned-off one stays, off by default. */
export function applyCategories(
  categories: CvSkillCategory[], own: Record<string, CvCategoryOverride>, order: string[] | null | undefined,
): CvSkillCategory[] {
  const out = new Map<string, CvSkillCategory>()
  for (const c of categories) {
    const o = own[c.id] ?? {}
    const include = o.include ?? !c.off_by_default
    out.set(c.id, {
      id: c.id,
      name: o.name ? { ru: o.name.ru?.trim() || c.name.ru, en: o.name.en?.trim() || c.name.en } : c.name,
      skills: applySkills(c.skills, o.skills),
      ...(include ? {} : { off_by_default: true }),
    })
  }
  for (const [id, o] of Object.entries(own)) {
    if (out.has(id) || !o.name || isEmptyText(o.name)) continue
    out.set(id, { id, name: o.name, skills: applySkills([], o.skills), ...(o.include === false ? { off_by_default: true } : {}) })
  }
  const first = [...new Set(order ?? [])].filter((id) => out.has(id))
  return [...first.map((id) => out.get(id)!), ...[...out.values()].filter((c) => !first.includes(c.id))]
}

const filled = (t: CvText | null | undefined): t is CvText => !!t && !isEmptyText(t)

/** The profile of a direction; the base one (or none, or an unknown id) — the profile as it is. */
export function applyDirection(profile: CvProfileDocument, id: string | undefined): CvProfileDocument {
  const d = findDirection(profile, id)
  const base = baseDirection(profile)
  if (!d || !base || d.id === base.id) return profile
  const levels = { ...profile.levels }
  for (const { value } of LEVELS) {
    const own = d.levels?.[value]?.title
    if (filled(own)) levels[value] = { ...levels[value], title: own }
  }
  const general = filled(d.about) ? d.about : null
  const aboutByLevel: Partial<Record<CvLevel, CvText>> = {}
  for (const { value } of LEVELS) {
    const own = d.about_by_level?.[value]
    if (filled(own)) aboutByLevel[value] = own
    else if (!general && profile.about_by_level[value]) aboutByLevel[value] = profile.about_by_level[value]
  }
  return {
    ...profile,
    levels,
    about: general ?? profile.about,
    about_by_level: aboutByLevel,
    skill_options: mergeOptions(profile.skill_options, d.skill_options ?? {}),
    skill_categories: applyCategories(profile.skill_categories, d.skill_categories ?? {}, d.category_order),
    companies: profile.companies.map((c) => ({
      ...c,
      positions: c.positions.map((p) => {
        const own = p.by_direction?.[d.id]
        return filled(own) ? { level: p.level, title: own } : { level: p.level, title: p.title }
      }),
    })),
  }
}
