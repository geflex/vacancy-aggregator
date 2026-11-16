import { Stack, Text } from '@mantine/core'
import { useSkills } from '../../../api/hooks'
import type { CvAchievement, CvSkillOptions } from '../../../api/types'
import { SkillOptionsTable } from '../SkillOptionsTable'
import { variantGroups } from '../../../lib/cvCategories'
import { SkillGroups } from './SkillGroups'
import { optionKey, shownName, skillKey, skillOptions } from '../../../lib/skills'
import { shownSkills } from '../../../lib/cv'
import { type MentionCompany, projectName, skillMentions } from '../../../lib/skillMentions'
import { Reset } from './common'
import { onKeys, showsAny } from './context'
import type { Ctx } from './context'

export function SkillsSection({ ctx }: { ctx: Ctx }) {
  const registry = useSkills().data
  const skillNames = (registry?.skills ?? []).filter((s) => !s.not_skill).map((s) => s.name)
  const v = ctx.variant
  const setMap = (field: 'core_skills', next: string[], base: string[] = []) => {
    // Own map = the difference from what is inherited (+ the profile default for core).
    const inherited = v.inherited[field] ?? {}
    const was = new Set([...base.map(skillKey), ...onKeys(inherited).map(skillKey)])
    for (const [k, on] of Object.entries(inherited)) if (!on) was.delete(skillKey(k))
    const now = new Set(next.map(skillKey))
    const own: Record<string, boolean> = {}
    for (const s of next) if (!was.has(skillKey(s))) own[s] = true
    for (const s of [...base, ...Object.keys(inherited)]) if (was.has(skillKey(s)) && !now.has(skillKey(s))) own[s] = false
    ctx.set([field], Object.keys(own).length ? own : undefined)
  }
  // Rows: every stack skill (with the variant's additions), skills without a mention, options set anywhere.
  const rows = new Map<string, string>()
  const add = (s: string) => !rows.has(skillKey(s)) && rows.set(skillKey(s), s)
  ctx.profile.companies.forEach((c) => c.stack.forEach(add))
  Object.values(ctx.effective.companies ?? {}).forEach((c) => Object.entries(c.stack ?? {}).forEach(([s, on]) => on && add(s)))
  const inStacks = new Set(rows.keys())
  const core = v.resolution.cv.core_skills
  core.forEach(add)
  const unmentioned = (s: string) => !inStacks.has(skillKey(s)) && core.some((x) => skillKey(x) === skillKey(s))
  ;[ctx.profile.skill_options, v.inherited.skills, v.own.skills].forEach((m) => Object.keys(m ?? {}).forEach(add))
  const inherited = (s: string) => skillOptions(s, ctx.profile.skill_options, v.inherited.skills)
  const ownOf = (s: string) => v.own.skills?.[optionKey(v.own.skills, s) ?? '']
  const setOption = (skill: string, field: keyof CvSkillOptions, value: boolean | string) => {
    // «Скрыть в навыках» is on by default for a skill without a mention (spec 018 §3.6).
    const was = inherited(skill)[field] ?? (field === 'hide_in_skills' && unmentioned(skill))
    const same = field === 'alias' ? (was as string | undefined ?? '').trim() === value : !!was === value
    ctx.set(['skills', optionKey(v.own.skills, skill) ?? skill, field], same ? undefined : value)
  }
  // «Группы» with the hidden skills too, greyed like in the stacks (spec 018 §6.2): the
  // profile's groups over the stacks of the variant's companies (as edited by it) and its skills
  // without a mention (§3.6); the order — the variant's, then the group's.
  const optionsOf = (s: string) => skillOptions(s, ctx.profile.skill_options, v.inherited.skills, v.own.skills)
  const included = new Set(v.resolution.cv.companies.map((c) => c.id))
  const members = new Map<string, string>()
  for (const c of ctx.profile.companies) {
    if (!included.has(c.id)) continue
    const changes = ctx.effective.companies?.[c.id]?.stack ?? {}
    const off = new Set(Object.entries(changes).filter(([, on]) => !on).map(([k]) => skillKey(k)))
    for (const s of [...c.stack, ...Object.keys(changes).filter((k) => changes[k])]) {
      if (!off.has(skillKey(s)) && !members.has(skillKey(s))) members.set(skillKey(s), s)
    }
  }
  const outside = new Set(core.map(skillKey).filter((k) => !members.has(k)))
  core.forEach((s) => !members.has(skillKey(s)) && members.set(skillKey(s), s))
  const lang = ctx.effective.lang ?? 'ru'
  // The variant's groups, for the mentions hint (spec 018 §3.8).
  const shownGroups = variantGroups(ctx.profile.skill_categories, ctx.effective).filter((g) => !g.hidden)
  // Where a skill is mentioned, by the variant's result (spec 018 §6.2, B66): its companies, their
  // stacks as edited by it, the achievements it includes.
  const mentionCompanies: MentionCompany[] = ctx.profile.companies
    .filter((c) => included.has(c.id))
    .map((c) => {
      const changes = ctx.effective.companies?.[c.id]?.stack ?? {}
      const off = (s: string) => Object.entries(changes).some(([k, on]) => !on && skillKey(k) === skillKey(s))
      const on = (a: CvAchievement) => v.resolution.elements[`companies.${c.id}.achievements.${a.id}`]?.included ?? true
      return {
        name: c.name,
        stack: [...c.stack.filter((s) => !off(s)), ...onKeys(changes)],
        removed: c.stack.filter(off),
        // The shown wording's skills (spec 031 §3.3).
        achievements: c.achievements.filter(on).map((a) => ({ skills: shownSkills(a, ctx.effective.companies?.[c.id]?.achievements?.[a.id]), project: a.project })),
        projects: new Map(c.projects.map((p) => [p.id, projectName(p.text, lang)])),
      }
    })
  const hiddenInSkills = (s: string) => {
    const o = optionsOf(s)
    return !!o.exclude || (outside.has(skillKey(s)) ? o.hide_in_skills !== false : !!o.hide_in_skills)
  }
  // «Только правки» (spec 009 §10): the rows with the variant's own options or «без упоминания».
  const ownCore = Object.keys(v.own.core_skills ?? {}).map(skillKey)
  const tableRows = [...rows.values()].filter((s) => {
    if (!ctx.onlyEdits) return true
    // By the name too: a reset row has no own key any more but stays in sight.
    return ctx.shows(['skills', optionKey(v.own.skills, s) ?? s]) || ownCore.includes(skillKey(s)) || ctx.shows(['core_skills', s])
  })
  const groupsEdited = showsAny(ctx, ['skill_categories'], ['skill_order'], ['category_order'])
  return (
    <Stack gap="sm">
      {(tableRows.length > 0 || ctx.shows(['core_skills'])) && <div>
        <Text size="sm" fw={500}>Настройки навыков</Text>
        <Text size="xs" c="dimmed" mb={4}>
          По умолчанию — из профиля и родителя; свои значения варианта отмечены оранжевым.
        </Text>
        <SkillOptionsTable skills={tableRows}
          value={(s) => skillOptions(s, ctx.profile.skill_options, v.inherited.skills, v.own.skills)}
          own={ownOf} onChange={setOption} mentions={(s) => skillMentions(s, mentionCompanies, shownGroups, lang)} onReset={(s) => ctx.set(['skills', optionKey(v.own.skills, s) ?? s], undefined)}
          unmentioned={unmentioned}
          addOptions={skillNames.filter((s) => !inStacks.has(skillKey(s)) && !core.some((x) => skillKey(x) === skillKey(s)))}
          onAdd={(s) => setMap('core_skills', [...core, s], ctx.profile.core_skills)}
          onRemove={(s) => setMap('core_skills', core.filter((x) => skillKey(x) !== skillKey(s)), ctx.profile.core_skills)} />
        <Reset ctx={ctx} path={['core_skills']} />
      </div>}
      {groupsEdited && <SkillGroups ctx={ctx} members={members} registryNames={skillNames}
        label={(s) => {
          const o = optionsOf(s)
          const mark = o.exclude ? ' (исключён)' : hiddenInSkills(s) ? ' (скрыт в навыках)' : ''
          return `${shownName(s, o)}${mark}`
        }}
        color={(s) => (hiddenInSkills(s) ? 'dimmed' : outside.has(skillKey(s)) ? 'teal.8' : undefined)} />}
    </Stack>
  )
}
