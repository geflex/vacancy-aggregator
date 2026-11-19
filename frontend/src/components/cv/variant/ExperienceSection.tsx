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
import { IconArrowBackUp, IconPencil } from '@tabler/icons-react'
import { useState } from 'react'
import { useSkills } from '../../../api/hooks'
import type { CvAchievement, CvCompany, CvCompanyOverride, CvText } from '../../../api/types'
import { ItemActions } from '../fields'
import { SortableSkills } from '../SortableSkills'
import { ItemAccordion } from '../../ItemAccordion'
import { isEmptyText, moved, shownSkills, textOf } from '../../../lib/cv'
import { shownName, skillKey, skillOptions } from '../../../lib/skills'
import { Include, IncludeCheckbox, Reset, TextOverride } from './common'
import { companiesInOrder, companyState } from './context'
import type { Ctx } from './context'
import { companyOverrideLines, wordingName } from './overrides'

/** «Показывать проекты» — a summary over the companies (spec 010 §5): shown in all — checked,
 * hidden in all — unchecked, mixed — indeterminate; a click sets all companies at once. And
 * «Группировать по проектам» — in «Опыт» and in «Вёрстка», the same values. Grouping is off while
 * no company shows projects. */
export function ProjectSwitches({ ctx }: { ctx: Ctx }) {
  const companies = ctx.profile.companies
  const shownOf = (id: string) => ctx.effective.companies?.[id]?.show_projects !== false
  const shown = companies.filter((c) => shownOf(c.id)).length
  const all = shown === companies.length
  const none = shown === 0
  // «Группировать по проектам» has nothing to group once no company with projects shows them.
  const noProjects = !companies.some((c) => c.projects.length > 0 && shownOf(c.id))
  const anyOwn = companies.some((c) => ctx.own(['companies', c.id, 'show_projects']) !== undefined)
  const setAll = (value: boolean) => ctx.setMany(companies.map((c) => {
    const parent = ctx.inheritedAt(['companies', c.id, 'show_projects'])
    return [['companies', c.id, 'show_projects'], parent === value ? undefined : value] as [string[], unknown]
  }))
  const resetAll = () => ctx.setMany(companies.map((c) => [['companies', c.id, 'show_projects'], undefined]))
  return (
    <>
      {companies.length > 0 && (!ctx.onlyEdits || anyOwn) && <Group gap={4}>
        <Checkbox size="xs" label="Показывать проекты" checked={all} indeterminate={!all && !none}
          onChange={(e) => setAll(e.currentTarget.checked)} />
        {anyOwn && <Tooltip label="Вернуть к основе"><ActionIcon size="xs" variant="subtle" color="orange"
          onClick={resetAll}><IconArrowBackUp size={14} /></ActionIcon></Tooltip>}
      </Group>}
      {ctx.shows(['layout', 'group_by_project']) && <Group gap={4}>
        <Tooltip label="Включите «Показывать проекты»" disabled={!noProjects}>
          <Switch size="xs" label="Группировать по проектам" disabled={noProjects}
            checked={!noProjects && ctx.effective.layout?.group_by_project === true}
            onChange={(e) => ctx.set(['layout', 'group_by_project'], e.currentTarget.checked)} />
        </Tooltip>
        <Reset ctx={ctx} path={['layout', 'group_by_project']} />
      </Group>}
    </>
  )
}

/** «Показывать проекты» of one company (spec 010 §5): three states — no own value is «inherited»
 * (indeterminate), checked — shown, unchecked — hidden; orange when set by the variant. */
function CompanyProjectsCheckbox({ ctx, company: c }: { ctx: Ctx; company: CvCompany }) {
  const path = ['companies', c.id, 'show_projects']
  const own = ctx.own(path)
  const effective = ctx.effective.companies?.[c.id]?.show_projects
  return (
    <Group gap={4} wrap="nowrap">
      <Checkbox size="xs" label="Показывать проекты" checked={own === true} indeterminate={own === undefined}
        color={own === undefined ? undefined : 'orange'}
        title={own === undefined
          ? `Унаследовано: проекты ${effective === false ? 'скрыты' : 'показаны'}`
          : own ? 'Показаны (переопределено)' : 'Скрыты (переопределено)'}
        onChange={(e) => ctx.set(path, e.currentTarget.checked)} />
      <Reset ctx={ctx} path={path} />
    </Group>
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

/** The open company: position, projects, achievements, stack (its row — ExperienceSection). */
function CompanyEditor({ ctx, company: c }: { ctx: Ctx; company: CvCompany }) {
  const base = ['companies', c.id]
  const ref = `companies.${c.id}`
  const resolved = ctx.variant.resolution.cv.companies.find((x) => x.id === c.id)
  const override = ctx.effective.companies?.[c.id] ?? {}
  const skillNames = (useSkills().data?.skills ?? []).filter((s) => !s.not_skill).map((s) => s.name)
  const [editing, setEditing] = useState<string | null>(null)
  const [editingPosition, setEditingPosition] = useState(false)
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
      {(shows('position') || shows('position_text') || shows('page_break') || shows('show_projects')) && <Group gap="xs" align="flex-end">
        {(shows('position') || shows('position_text')) && <PositionChoice ctx={ctx} company={c} lang={lang} onOwn={() => setEditingPosition(true)} />}
        {shows('page_break') && <Checkbox size="xs" label="Разрыв страницы перед компанией" checked={override.page_break === true}
          onChange={(e) => ctx.set([...base, 'page_break'],
            e.currentTarget.checked ? true : ctx.inheritedAt([...base, 'page_break']) === true ? false : undefined)} />}
        {shows('show_projects') && <CompanyProjectsCheckbox ctx={ctx} company={c} />}
      </Group>}
      {(positionOwn(override) || editingPosition) && (
        <TextOverride ctx={ctx} path={[...base, 'position_text']} base={positionTitle(c, override)} label="Своя должность" unsets={['position']} />
      )}
      {override.show_projects !== false && c.projects.filter((p) => ctx.shows([...base, 'projects', p.id])).map((p) => (
        <Include key={p.id} ctx={ctx} path={[...base, 'projects', p.id]} element={`${ref}.projects.${p.id}`}
          label={<Text size="sm" c="dimmed">Проект: {textOf(p.text, lang) || textOf(p.text, lang === 'ru' ? 'en' : 'ru')}</Text>} />
      ))}
      {achievements.map((a, i) => {
        const own = override.achievements?.[a.id]?.text
        const text = shownText(a, override.achievements?.[a.id])
        const wording = override.achievements?.[a.id]?.wording
        const aPath = [...base, 'achievements', a.id]
        return (
          <Stack key={a.id} gap={2} pl="xs">
            <Group gap={4} wrap="nowrap" align="flex-start">
              <Include ctx={ctx} path={aPath} element={`${ref}.achievements.${a.id}`} label={
                <Text size="sm">
                  {textOf(text, lang) || <Text span c="red">нет перевода ({lang})</Text>}
                  {wording && wording !== 'main' && !(own && !isEmptyText(own)) && (
                    <Badge size="xs" ml={4} variant="light" color="grape">{wordingName(ctx, c.id, a.id, wording)}</Badge>
                  )}
                  {shownSkills(a, override.achievements?.[a.id]).map((s) => <Badge key={s} size="xs" ml={4} variant="outline">{s}</Badge>)}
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
            {(a.wordings?.length ?? 0) > 0 && (
              <WordingChoice ctx={ctx} company={c} achievement={a} onOwn={() => setEditing(a.id)} />
            )}
            {editing === a.id && <TextOverride ctx={ctx} path={[...aPath, 'text']} base={text} label="Текст достижения" multiline unsets={['wording']} />}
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

const OWN = '__own'

/** The text an achievement shows with a variant's choice: an own text, a wording or the main one. */
function shownText(a: CvAchievement, own: { text?: CvText; wording?: string } | undefined): CvText {
  if (own?.text && !isEmptyText(own.text)) return own.text
  const w = own?.wording && own.wording !== 'main' ? a.wordings?.find((x) => x.id === own.wording) : undefined
  return w?.text ?? a.text
}

const positionOwn = (o: CvCompanyOverride) => !!o.position_text && !isEmptyText(o.position_text)

/** The chosen position's text (not an own one): the chosen id, else the company's first. */
function positionTitle(c: CvCompany, o: CvCompanyOverride): CvText | undefined {
  return (c.positions.find((p) => p.id === o.position) ?? c.positions[0])?.title
}

/** The position: one of the company's or an own text; the nearest choice wins (spec 031 §4.2). */
function PositionChoice({ ctx, company: c, lang, onOwn }: { ctx: Ctx; company: CvCompany; lang: 'ru' | 'en'; onOwn: () => void }) {
  const base = ['companies', c.id]
  const o = ctx.effective.companies?.[c.id] ?? {}
  const value = positionOwn(o) ? OWN : (o.position && c.positions.some((p) => p.id === o.position) ? o.position : c.positions[0]?.id ?? null)
  const name = (t: CvText) => textOf(t, lang) || textOf(t, lang === 'ru' ? 'en' : 'ru') || 'без названия'
  const data = [
    ...c.positions.map((p, i) => ({ value: p.id, label: `${name(p.title)}${i === 0 ? ' (по умолчанию)' : ''}` })),
    { value: OWN, label: 'Свой текст' },
  ]
  const choose = (v: string | null) => {
    if (v === OWN) {
      onOwn()
      return
    }
    // The parent's choice again — no own override.
    const inherited = ctx.variant.inherited.companies?.[c.id] ?? {}
    const parent = positionOwn(inherited) ? OWN : (inherited.position ?? c.positions[0]?.id)
    ctx.setMany([[[...base, 'position'], v === parent ? undefined : v ?? undefined], [[...base, 'position_text'], undefined]])
  }
  return (
    <Group gap={4} wrap="nowrap" align="flex-end">
      <Select size="xs" w={260} label="Должность" data={data} value={value} allowDeselect={false} onChange={choose}
        renderOption={({ option }) => <Tooltip label={option.label} openDelay={400}><Text size="xs" truncate>{option.label}</Text></Tooltip>} />
      <Reset ctx={ctx} path={[...base, 'position']} />
      <Reset ctx={ctx} path={[...base, 'position_text']} />
    </Group>
  )
}

/** An achievement's wording: the main one, an additional one or an own text (spec 031 §4.3). */
function WordingChoice({ ctx, company: c, achievement: a, onOwn }: { ctx: Ctx; company: CvCompany; achievement: CvAchievement; onOwn: () => void }) {
  const path = ['companies', c.id, 'achievements', a.id]
  const own = ctx.effective.companies?.[c.id]?.achievements?.[a.id]
  const value = own?.text && !isEmptyText(own.text) ? OWN : (own?.wording && a.wordings?.some((w) => w.id === own.wording) ? own.wording : 'main')
  const full = (t: CvText) => textOf(t, 'ru') || textOf(t, 'en')
  const data = [
    { value: 'main', label: wordingName(ctx, c.id, a.id, 'main'), full: full(a.text) },
    ...(a.wordings ?? []).map((w) => ({ value: w.id, label: wordingName(ctx, c.id, a.id, w.id), full: full(w.text) })),
    { value: OWN, label: 'Свой текст', full: '' },
  ]
  const choose = (v: string | null) => {
    if (v === OWN) {
      onOwn()
      return
    }
    const inherited = ctx.variant.inherited.companies?.[c.id]?.achievements?.[a.id]
    const parent = inherited?.text && !isEmptyText(inherited.text) ? OWN : (inherited?.wording ?? 'main')
    ctx.setMany([[[...path, 'wording'], v === parent ? undefined : v ?? undefined], [[...path, 'text'], undefined]])
  }
  return (
    <Group gap={4} wrap="nowrap" pl={28}>
      <Select size="xs" w={260} placeholder="Формулировка" data={data.map(({ value: v, label }) => ({ value: v, label }))} value={value}
        allowDeselect={false} onChange={choose} aria-label="Формулировка"
        renderOption={({ option }) => {
          const text = data.find((d) => d.value === option.value)?.full
          return <Tooltip label={text} disabled={!text} multiline maw={420} openDelay={300}><Text size="xs">{option.label}</Text></Tooltip>
        }} />
      <Reset ctx={ctx} path={[...path, 'wording']} />
    </Group>
  )
}
