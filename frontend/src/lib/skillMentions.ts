import type { CvCompany, CvLang, CvSkillCategory, CvText } from '../api/types'
import { allSkills } from './cv'
import { skillKey } from './skills'

/** A company as the resume sees it: its stack, what is removed from it, its achievements. */
export interface MentionCompany {
  name: string
  stack: string[]
  /** Removed from the company's stack by a variant (spec 009 §4.2). */
  removed: string[]
  achievements: { skills: string[]; project?: string | null }[]
  /** Project id → its name. */
  projects: Map<string, string>
}

/** Where a skill is in one company (spec 018 §6.1, B66). */
export interface CompanyMention {
  company: string
  stack: 'in' | 'removed' | 'no'
  achievements: number
  /** Achievements per project, by the project's name. */
  projects: { name: string; count: number }[]
}

export interface SkillMentions {
  companies: CompanyMention[]
  /** Names of the «Навыки» groups the skill is in. */
  groups: string[]
}

const has = (list: string[], key: string) => list.some((s) => skillKey(s) === key)

/** A project's name for a hint: its text in the language (or the other one), cut short. */
export function projectName(text: CvText, lang: CvLang): string {
  const full = (text[lang] || text[lang === 'ru' ? 'en' : 'ru'] || '').trim().split('\n')[0]
  return full.length > 40 ? `${full.slice(0, 39)}…` : full
}

/** The profile's companies as they are, all of them (no variant). */
export function profileCompanies(companies: CvCompany[], lang: CvLang = 'ru'): MentionCompany[] {
  return companies.map((c) => ({
    name: c.name,
    stack: c.stack,
    removed: [],
    // Any wording's skills: a mention is not about what is shown (spec 031 §3.3).
    achievements: c.achievements.map((a) => ({ skills: allSkills(a), project: a.project })),
    projects: new Map(c.projects.map((p) => [p.id, projectName(p.text, lang)])),
  }))
}

/**
 * Where a skill is mentioned: per company — in its stack (or removed from it) and the number of
 * achievements with it among their technologies (by project); then the «Навыки» groups. The text
 * of achievements is not looked into (spec 018 §6.1, B66).
 */
export function skillMentions(skill: string, companies: MentionCompany[], categories: CvSkillCategory[], lang: CvLang = 'ru'): SkillMentions {
  const key = skillKey(skill)
  const found: CompanyMention[] = []
  for (const c of companies) {
    const stack = has(c.stack, key) ? 'in' : has(c.removed, key) ? 'removed' : 'no'
    const withSkill = c.achievements.filter((a) => has(a.skills, key))
    if (stack === 'no' && !withSkill.length) continue
    const byProject = new Map<string, number>()
    for (const a of withSkill) if (a.project && c.projects.has(a.project)) byProject.set(a.project, (byProject.get(a.project) ?? 0) + 1)
    found.push({
      company: c.name,
      stack,
      achievements: withSkill.length,
      projects: [...byProject].map(([id, count]) => ({ name: c.projects.get(id) || id, count })),
    })
  }
  const groups = categories.filter((cat) => has(cat.skills, key)).map((cat) => cat.name[lang] || cat.name.ru || cat.id)
  return { companies: found, groups }
}

/** The hint's lines: «Acme — в стеке; достижения: 3 (проект «X»: 2)», then the groups. */
export function mentionLines(m: SkillMentions): string[] {
  const lines = m.companies.map((c) => {
    const parts = [c.stack === 'in' ? 'в стеке' : c.stack === 'removed' ? 'убран из стека' : 'не в стеке']
    if (c.achievements) {
      const projects = c.projects.map((p) => `проект «${p.name}»: ${p.count}`).join(', ')
      parts.push(`достижения: ${c.achievements}${projects ? ` (${projects})` : ''}`)
    }
    return `${c.company} — ${parts.join('; ')}`
  })
  if (m.groups.length) lines.push(`Группы «Навыков»: ${m.groups.join(', ')}`)
  return lines
}
