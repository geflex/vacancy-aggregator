import {
  ActionIcon,
  Badge,
  Checkbox,
  Group,
  Select,
  Stack,
  Switch,
  Text,
  Tooltip,
} from '@mantine/core'
import { IconPencil } from '@tabler/icons-react'
import { useState } from 'react'
import { useSkills } from '../../../api/hooks'
import type { CvCompany, CvLevel, CvText } from '../../../api/types'
import { ItemActions } from '../fields'
import { SortableSkills } from '../SortableSkills'
import { ItemAccordion } from '../../ItemAccordion'
import { LEVELS, isEmptyText, moved, textOf } from '../../../lib/cv'
import { shownName, skillKey, skillOptions } from '../../../lib/skills'
import { Include, IncludeCheckbox, Reset, TextOverride } from './common'
import { companiesInOrder, companyState } from './context'
import type { Ctx } from './context'
import { companyOverrideLines } from './overrides'

/** «Показывать проекты» and «Группировать по проектам» — in «Опыт» and in «Вёрстка», the same
 * values (spec 010 §5). Grouping is off while projects are hidden. */
export function ProjectSwitches({ ctx }: { ctx: Ctx }) {
  const shown = ctx.effective.show_projects !== false
  return (
    <>
      {ctx.shows(['show_projects']) && <Group gap={4}>
        <Switch size="xs" label="Показывать проекты" checked={shown}
          onChange={(e) => ctx.set(['show_projects'], e.currentTarget.checked)} />
        <Reset ctx={ctx} path={['show_projects']} />
      </Group>}
      {ctx.shows(['layout', 'group_by_project']) && <Group gap={4}>
        <Tooltip label="Включите «Показывать проекты»" disabled={shown}>
          <Switch size="xs" label="Группировать по проектам" disabled={!shown}
            checked={shown && ctx.effective.layout?.group_by_project === true}
            onChange={(e) => ctx.set(['layout', 'group_by_project'], e.currentTarget.checked)} />
        </Tooltip>
        <Reset ctx={ctx} path={['layout', 'group_by_project']} />
      </Group>}
    </>
  )
}

export function ExperienceSection({ ctx }: { ctx: Ctx }) {
  const all = companiesInOrder(ctx)
  // «Только правки» (spec 009 §10): the companies with edits, all of them with an own order.
  const companies = ctx.shows(['company_order']) ? all : all.filter((c) => ctx.shows(['companies', c.id]))
  // Companies are collapsed; one at a time is open (spec 011 §4, 001 §8.0); with «Только правки» —
  // every one with edits (the section remounts when it is switched).
  const [open, setOpen] = useState<string | null>(null)
  const [openMany, setOpenMany] = useState(() => all.filter((c) => ctx.own(['companies', c.id]) !== undefined).map((c) => c.id))
  return (
    <Stack gap="sm">
      <ProjectSwitches ctx={ctx} />
      <ItemAccordion items={companies} keyOf={(c) => c.id} value={open} onChange={setOpen}
        many={ctx.onlyEdits ? { value: openMany, onChange: setOpenMany } : undefined}
        leading={(c) => <IncludeCheckbox ctx={ctx} path={['companies', c.id]} element={`companies.${c.id}`} />}
        title={(c) => <CompanyTitle ctx={ctx} company={c} />}
        summary={(c) => {
          const resolved = ctx.variant.resolution.cv.companies.find((x) => x.id === c.id)
          return resolved ? `${resolved.position} · ${resolved.dates}` : ''
        }}
        actions={(c, i) => (
          <Group gap={2} wrap="nowrap">
            <Reset ctx={ctx} path={['companies', c.id, 'include']} />
            <ItemActions index={i} count={companies.length}
              onMove={(a, b) => ctx.set(['company_order'], moved(all, all.indexOf(companies[a]), all.indexOf(companies[b])).map((x) => x.id))} />
          </Group>
        )}>
        {(c) => <CompanyEditor ctx={ctx} company={c} />}
      </ItemAccordion>
      {ctx.shows(['company_order']) && <Group gap={4}><Text size="xs" c="dimmed">Порядок компаний</Text><Reset ctx={ctx} path={['company_order']} /></Group>}
    </Stack>
  )
}

function CompanyTitle({ ctx, company: c }: { ctx: Ctx; company: CvCompany }) {
  const { override, errors, changed, included } = companyState(ctx, c)
  return (
    <Text span inherit c={errors.length ? 'red' : undefined} opacity={included ? 1 : 0.5}>
      {c.name}
      {override.page_break === true && <Badge size="xs" ml={6} variant="light" color="gray">разрыв страницы</Badge>}
      {changed && (
        <Tooltip multiline maw={420} label={companyOverrideLines(ctx, c).map((line) => <div key={line}>{line}</div>)}>
          <Badge size="xs" ml={6} variant="light" color="orange">переопределено</Badge>
        </Tooltip>
      )}
      {errors.length > 0 && <Badge size="xs" ml={6} variant="light" color="red">ошибки: {errors.length}</Badge>}
    </Text>
  )
}

/** The position text the variant would show without its own text (spec 031 §4.2): the chosen
 * level's, else the highest not above the variant's; the company's title or the level's default. */
function foundPosition(ctx: Ctx, c: CvCompany): CvText | undefined {
  const order = LEVELS.map((l) => l.value)
  const top = order.indexOf(ctx.effective.level ?? 'senior')
  const fitting = c.positions.filter((p) => order.indexOf(p.level) <= top).map((p) => p.level)
  const level: CvLevel | undefined = ctx.effective.companies?.[c.id]?.position
    ?? fitting.sort((a, b) => order.indexOf(b) - order.indexOf(a))[0]
  if (!level) return undefined
  const own = c.positions.find((p) => p.level === level)?.title
  return own && !isEmptyText(own) ? own : ctx.profile.levels[level].position
}

/** The open company: position, projects, achievements, stack (its row — ExperienceSection). */
function CompanyEditor({ ctx, company: c }: { ctx: Ctx; company: CvCompany }) {
  const base = ['companies', c.id]
  const ref = `companies.${c.id}`
  const resolved = ctx.variant.resolution.cv.companies.find((x) => x.id === c.id)
  const override = ctx.effective.companies?.[c.id] ?? {}
  const skillNames = (useSkills().data?.skills ?? []).filter((s) => !s.not_skill).map((s) => s.name)
  const [editing, setEditing] = useState<string | null>(null)
  const [positionText, setPositionText] = useState(false)
  const directionName = (id: string) => ctx.baseProfile.directions?.find((d) => d.id === id)?.specialization ?? id
  const changes = override.stack ?? {}
  const removed = c.stack.filter((s) => Object.entries(changes).some(([k, on]) => !on && skillKey(k) === skillKey(s)))
  const added = Object.entries(changes).filter(([, on]) => on).map(([k]) => k)
  // The variant's stack in its order (spec 018 §3.4): listed first, then the profile's, then added.
  const first = new Map((override.stack_order ?? []).map((s, i) => [skillKey(s), i]))
  const stack = [...c.stack.filter((s) => !removed.includes(s)), ...added]
    .map((s, i) => [s, i] as const)
    .sort(([a, i], [b, j]) => (first.get(skillKey(a)) ?? 1e9) - (first.get(skillKey(b)) ?? 1e9) || i - j)
    .map(([s]) => s)
  const optionsOf = (s: string) => skillOptions(s, ctx.profile.skill_options, ctx.variant.inherited.skills, ctx.variant.own.skills)
  const order = override.achievement_order ?? []
  const allAchievements = [
    ...order.map((id) => c.achievements.find((a) => a.id === id)).filter((a) => !!a),
    ...c.achievements.filter((a) => !order.includes(a.id)),
  ]
  // «Только правки» (spec 009 §10): with an own order — the whole list, else the edited ones.
  const achievements = ctx.shows([...base, 'achievement_order'])
    ? allAchievements
    : allAchievements.filter((a) => ctx.shows([...base, 'achievements', a.id]))
  const shows = (key: string) => ctx.shows([...base, key])
  const lang = ctx.effective.lang ?? 'ru'
  if (!resolved) return null
  return (
    <Stack gap={6}>
      {(shows('position') || shows('position_title') || shows('page_break')) && <Group gap="xs">
        {shows('position') && <Select size="xs" w={200} placeholder="Должность: авто" clearable value={override.position ?? null}
          data={c.positions.map((p) => ({ value: p.level, label: LEVELS.find((l) => l.value === p.level)?.label ?? p.level }))}
          onChange={(v) => ctx.set([...base, 'position'], v ?? undefined)} />}
        {(shows('position') || shows('position_title')) && (
          <Tooltip label="Свой текст должности в этом варианте">
            <ActionIcon size="sm" variant="subtle" color={override.position_title ? 'orange' : undefined}
              onClick={() => setPositionText(!positionText)}><IconPencil size={14} /></ActionIcon>
          </Tooltip>
        )}
        {shows('page_break') && <Checkbox size="xs" label="Разрыв страницы перед компанией" checked={override.page_break === true}
          onChange={(e) => ctx.set([...base, 'page_break'],
            e.currentTarget.checked ? true : ctx.inheritedAt([...base, 'page_break']) === true ? false : undefined)} />}
      </Group>}
      {(positionText || (ctx.own([...base, 'position_title']) !== undefined && shows('position_title'))) && (
        <TextOverride ctx={ctx} path={[...base, 'position_title']} base={foundPosition(ctx, c)} label="Текст должности" />
      )}
      {ctx.effective.show_projects !== false && c.projects.filter((p) => ctx.shows([...base, 'projects', p.id])).map((p) => (
        <Include key={p.id} ctx={ctx} path={[...base, 'projects', p.id]} element={`${ref}.projects.${p.id}`}
          label={<Text size="sm" c="dimmed">Проект: {textOf(p.text, lang) || textOf(p.text, lang === 'ru' ? 'en' : 'ru')}</Text>} />
      ))}
      {achievements.map((a, i) => {
        const own = override.achievements?.[a.id]?.text
        const text = (own && !isEmptyText(own) ? own : a.text)
        const aPath = [...base, 'achievements', a.id]
        return (
          <Stack key={a.id} gap={2} pl="xs">
            <Group gap={4} wrap="nowrap" align="flex-start">
              <Include ctx={ctx} path={aPath} element={`${ref}.achievements.${a.id}`} label={
                <Text size="sm">
                  {textOf(text, lang) || <Text span c="red">нет перевода ({lang})</Text>}
                  {a.levels.length > 0 && <Badge size="xs" ml={4} variant="light" color="grape">{a.levels.join(', ')}</Badge>}
                  {(a.directions ?? []).length > 0 && (
                    <Badge size="xs" ml={4} variant="light" color="teal">{(a.directions ?? []).map(directionName).join(', ')}</Badge>
                  )}
                  {a.skills.map((s) => <Badge key={s} size="xs" ml={4} variant="outline">{s}</Badge>)}
                  {own && !isEmptyText(own) && <Badge size="xs" ml={4} color="orange" variant="light">свой текст</Badge>}
                </Text>
              } />
              <Tooltip label="Свой текст в этом варианте">
                <ActionIcon size="sm" variant="subtle" onClick={() => setEditing(editing === a.id ? null : a.id)}><IconPencil size={14} /></ActionIcon>
              </Tooltip>
              <ItemActions index={i} count={achievements.length}
                onMove={(x, y) => ctx.set([...base, 'achievement_order'],
                  moved(allAchievements, allAchievements.indexOf(achievements[x]), allAchievements.indexOf(achievements[y])).map((z) => z.id))} />
            </Group>
            {editing === a.id && <TextOverride ctx={ctx} path={[...aPath, 'text']} base={a.text} label="Текст достижения" multiline />}
          </Stack>
        )
      })}
      {(shows('stack') || shows('stack_order')) && <Group gap={4} wrap="nowrap" align="flex-start">
        <Text size="sm" fw={500}>Стек:</Text>
        <div style={{ flex: 1 }}>
          <SortableSkills skills={stack} onReorder={(next) => ctx.set([...base, 'stack_order'], next)}
            label={(s) => {
              const o = optionsOf(s)
              const mark = o.exclude ? ' (исключён)' : o.hide_in_stacks ? ' (скрыт в стеках)' : ''
              return `${added.includes(s) ? '+ ' : ''}${shownName(s, o)}${mark}`
            }}
            color={(s) => (optionsOf(s).hide_in_stacks || optionsOf(s).exclude ? 'dimmed' : added.includes(s) ? 'orange.8' : undefined)}
            removeLabel="Убрать из стека компании"
            onRemove={(s) => ctx.set([...base, 'stack', s], added.includes(s) ? undefined : false)}
            addOptions={[
              { group: 'Убранные из стека', items: removed },
              { group: 'Навыки реестра', items: skillNames.filter((s) => !c.stack.some((x) => skillKey(x) === skillKey(s)) && !added.includes(s)) },
            ]}
            onAdd={(s) => ctx.set([...base, 'stack', Object.keys(changes).find((k) => skillKey(k) === skillKey(s)) ?? s], removed.includes(s) ? undefined : true)} />
        </div>
        <Reset ctx={ctx} path={[...base, 'stack']} />
        <Reset ctx={ctx} path={[...base, 'stack_order']} />
      </Group>}
    </Stack>
  )
}
