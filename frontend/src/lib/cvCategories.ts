import type { CvCategoryOverride, CvOverrides, CvSkillCategory, CvText } from '../api/types'
import { isEmptyText } from './cv'
import { skillKey } from './skills'

/** A «Навыки» group in a variant, hidden ones too (spec 018 §3.8). */
export interface VariantGroup extends CvSkillCategory {
  hidden: boolean
  /** Not in the profile: the variant's (or a parent's) own group. */
  own: boolean
  /** The profile's skills of the group removed by the overrides. */
  removed: string[]
}

function applySkills(base: string[], changes: Record<string, boolean> | undefined): string[] {
  const off = new Set(Object.entries(changes ?? {}).filter(([, on]) => !on).map(([k]) => skillKey(k)))
  const out = new Map<string, string>()
  for (const s of [...base, ...Object.entries(changes ?? {}).filter(([, on]) => on).map(([k]) => k)]) {
    if (!off.has(skillKey(s)) && !out.has(skillKey(s))) out.set(skillKey(s), s)
  }
  return [...out.values()]
}

const nameOver = (base: CvText, own: CvText | undefined): CvText =>
  own ? { ru: own.ru?.trim() || base.ru, en: own.en?.trim() || base.en } : base

const removedOf = (c: CvCategoryOverride | undefined) =>
  Object.entries(c?.skills ?? {}).filter(([, on]) => !on).map(([k]) => k)

/** The groups of a variant by its (effective) overrides, in its order: `category_order` first, then
 * the profile's, then its own; mirrors `cv/categories.py`. A nameless group not in the profile is left out. */
export function variantGroups(profile: CvSkillCategory[], o: CvOverrides): VariantGroup[] {
  const own = o.skill_categories ?? {}
  const out = new Map<string, VariantGroup>()
  for (const cat of profile) {
    const c = own[cat.id]
    out.set(cat.id, {
      id: cat.id,
      name: nameOver(cat.name, c?.name),
      skills: applySkills(cat.skills, c?.skills),
      // Off by default in the profile — only where a variant includes it (spec 009 §3.1).
      hidden: (c?.include ?? !cat.off_by_default) === false,
      own: false,
      removed: removedOf(c).filter((s) => cat.skills.some((x) => skillKey(x) === skillKey(s))),
    })
  }
  for (const [id, c] of Object.entries(own)) {
    if (out.has(id) || !c.name || isEmptyText(c.name)) continue
    out.set(id, { id, name: c.name, skills: applySkills([], c.skills), hidden: c.include === false, own: true, removed: [] })
  }
  const first = [...new Set(o.category_order ?? [])].filter((id) => out.has(id))
  return [...first.map((id) => out.get(id)!), ...[...out.values()].filter((g) => !first.includes(g.id))]
}
