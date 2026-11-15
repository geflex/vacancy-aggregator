import { ActionIcon, Anchor, Button, Group, Stack, Text, Tooltip } from '@mantine/core'
import { IconEye, IconEyeOff, IconPlus } from '@tabler/icons-react'
import type { CvCategoryOverride, CvText } from '../../../api/types'
import { moved, newId, textOf } from '../../../lib/cv'
import { type VariantGroup, variantGroups } from '../../../lib/cvCategories'
import { skillKey } from '../../../lib/skills'
import { ItemActions } from '../fields'
import { SortableSkills } from '../SortableSkills'
import { Reset, TextOverride } from './common'
import { showsAny } from './context'
import type { Ctx } from './context'

/**
 * «Группы» of a variant (spec 018 §3.8, §6.2): the profile's groups with the variant's changes over
 * the parent's — name, hiding, skills added and removed, the order of groups and of skills in them,
 * its own groups. Only the differences are stored, so the profile's edits still reach the variant.
 */
export function SkillGroups({ ctx, members, registryNames, label, color }: {
  ctx: Ctx
  /** Skills of the variant's stacks and its skills without a mention, by key. */
  members: Map<string, string>
  registryNames: string[]
  label: (skill: string) => string
  color: (skill: string) => string | undefined
}) {
  const v = ctx.variant
  const lang = ctx.effective.lang ?? 'ru'
  const allGroups = variantGroups(ctx.profile.skill_categories, ctx.effective)
  // «Только правки» (spec 009 §10): with an own order of groups — all of them, else the edited ones.
  const groups = ctx.shows(['category_order'])
    ? allGroups
    : allGroups.filter((g) => showsAny(ctx, ['skill_categories', g.id], ['skill_order', g.id]))
  const move = (a: number, b: number) =>
    ctx.set(['category_order'], moved(allGroups, allGroups.indexOf(groups[a]), allGroups.indexOf(groups[b])).map((x) => x.id))
  const inherited = new Map(variantGroups(ctx.profile.skill_categories, v.inherited).map((g) => [g.id, g]))
  const has = (list: string[], s: string) => list.some((x) => skillKey(x) === skillKey(s))
  const shownGroups = groups.filter((g) => !g.hidden)
  const inGroup = (s: string) => shownGroups.some((g) => has(g.skills, s))
  const nameOf = (t: CvText) => textOf(t, lang) || textOf(t, 'ru') || textOf(t, 'en')
  const path = (g: VariantGroup, ...rest: string[]) => ['skill_categories', g.id, ...rest]
  // Created by this variant: removed by ×, not hidden.
  const created = (g: VariantGroup) => !inherited.has(g.id) && !ctx.profile.skill_categories.some((c) => c.id === g.id)
  const ownSkills = (g: VariantGroup) => (ctx.own(path(g, 'skills')) as Record<string, boolean> | undefined) ?? {}
  const setSkill = (g: VariantGroup, skill: string, on: boolean) => {
    const map = Object.fromEntries(Object.entries(ownSkills(g)).filter(([k]) => skillKey(k) !== skillKey(skill)))
    const base = inherited.get(g.id)
    if (on !== (!!base && has(base.skills, skill))) map[skill] = on
    ctx.set(path(g, 'skills'), Object.keys(map).length ? map : undefined)
  }
  const setHidden = (g: VariantGroup, hidden: boolean) => {
    const base = inherited.get(g.id)
    const wasHidden = base ? base.hidden : false
    ctx.set(path(g, 'include'), hidden === wasHidden ? undefined : !hidden)
  }
  const ordered = (g: VariantGroup) => {
    const first = new Map((ctx.effective.skill_order?.[g.id] ?? []).map((s, i) => [skillKey(s), i]))
    const at = new Map(g.skills.map((s, i) => [skillKey(s), i]))
    return [...g.skills].sort((a, b) => (first.get(skillKey(a)) ?? 1e9) - (first.get(skillKey(b)) ?? 1e9) || at.get(skillKey(a))! - at.get(skillKey(b))!)
  }
  const remove = (g: VariantGroup) => {
    const order = ctx.effective.category_order?.filter((id) => id !== g.id)
    ctx.setMany([
      [['skill_categories', g.id], undefined],
      [['skill_order', g.id], undefined],
      ...(ctx.own(['category_order']) !== undefined ? [[['category_order'], order?.length ? order : undefined] as [string[], unknown]] : []),
    ])
  }
  const stackSkills = [...members.values()]
  return (
    <Stack gap="sm">
      <Group gap={4}>
        <Text size="sm" fw={500}>Группы</Text>
        <Reset ctx={ctx} path={['category_order']} />
      </Group>
      <Text size="xs" c="dimmed" mt={-8}>
        По умолчанию — группы профиля; вариант меняет название, состав и порядок, скрывает группы и добавляет свои.
        Перетащите навык, чтобы поменять порядок. Серым — навыки, которых в резюме варианта нет или они скрыты.
      </Text>
      {groups.map((g, i) => {
        const added = Object.entries(ctx.effective.skill_categories?.[g.id]?.skills ?? {}).filter(([, on]) => on).map(([k]) => k)
        const addedHere = (s: string) => !g.own && has(added, s)
        // Of the profile's or the parent's skills of the group.
        const removed = [...new Map([...g.removed, ...(inherited.get(g.id)?.skills ?? [])]
          .filter((s) => !has(g.skills, s)).map((s) => [skillKey(s), s])).values()]
        const others = stackSkills.filter((s) => !has(g.skills, s) && !has(removed, s))
        return (
          <div key={g.id} style={{ borderTop: i ? '1px solid var(--mantine-color-default-border)' : undefined, paddingTop: i ? 8 : 0 }}>
            <Group gap="xs" wrap="nowrap" justify="space-between">
              <Group gap={4} wrap="nowrap" style={{ minWidth: 0 }}>
                <Text size="sm" fw={500} c={g.hidden ? 'dimmed' : undefined} truncate title={nameOf(g.name)}>
                  {nameOf(g.name) || 'Без названия'}
                </Text>
                {g.hidden && <Text size="xs" c="dimmed">скрыта</Text>}
                {g.own && <Text size="xs" c="orange.8">своя группа</Text>}
                {!created(g) && <Reset ctx={ctx} path={['skill_categories', g.id]} />}
              </Group>
              <Group gap={2} wrap="nowrap">
                {!created(g) && (
                  <Tooltip label={g.hidden ? 'Показать группу' : 'Скрыть группу в этом варианте'}>
                    <ActionIcon size="sm" variant="subtle" color={g.hidden ? 'orange' : 'gray'} onClick={() => setHidden(g, !g.hidden)}>
                      {g.hidden ? <IconEyeOff size={14} /> : <IconEye size={14} />}
                    </ActionIcon>
                  </Tooltip>
                )}
                <ItemActions index={i} count={groups.length}
                  onMove={move}
                  onDelete={created(g) ? () => remove(g) : undefined} />
              </Group>
            </Group>
            {!g.hidden && (
              <Stack gap={6} mt={4}>
                <TextOverride ctx={ctx} path={path(g, 'name')} label={<Text size="xs" c="dimmed">Название</Text>}
                  base={g.own ? undefined : ctx.profile.skill_categories.find((c) => c.id === g.id)?.name} />
                <Group gap={4} wrap="nowrap" align="flex-start">
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <SortableSkills skills={ordered(g)} onReorder={(next) => ctx.set(['skill_order', g.id], next)}
                      label={(s) => `${addedHere(s) ? '+ ' : ''}${label(s)}${members.has(skillKey(s)) ? '' : ' (нет в стеках)'}`}
                      color={(s) => (members.has(skillKey(s)) ? color(s) : 'dimmed') ?? (addedHere(s) ? 'orange.8' : undefined)}
                      removeLabel="Убрать из группы в этом варианте"
                      onRemove={(s) => setSkill(g, s, false)}
                      addOptions={[
                        { group: 'Убранные из группы', items: removed },
                        { group: 'Без группы', items: others.filter((s) => !inGroup(s)) },
                        { group: 'Из других групп', items: others.filter(inGroup) },
                        { group: 'Не из стеков (для навыков без упоминания)', items: registryNames.filter((s) => !members.has(skillKey(s)) && !has(g.skills, s) && !has(removed, s)) },
                      ]}
                      onAdd={(s) => setSkill(g, s, true)} />
                  </div>
                  <Reset ctx={ctx} path={['skill_order', g.id]} />
                  <Reset ctx={ctx} path={path(g, 'skills')} />
                </Group>
                {removed.length > 0 && (
                  <Text size="xs" c="dimmed">
                    Убраны:{' '}
                    {removed.map((s, j) => (
                      <span key={s}>
                        {j > 0 && ', '}
                        <Tooltip label="Вернуть в группу">
                          <Anchor size="xs" c="dimmed" td="line-through" onClick={() => setSkill(g, s, true)}>{s}</Anchor>
                        </Tooltip>
                      </span>
                    ))}
                  </Text>
                )}
              </Stack>
            )}
          </div>
        )
      })}
      <Button size="xs" variant="subtle" w="fit-content" leftSection={<IconPlus size={14} />}
        onClick={() => ctx.set(['skill_categories', newId()], { name: { ru: 'Новая группа' } } satisfies CvCategoryOverride)}>
        Группа
      </Button>
    </Stack>
  )
}
