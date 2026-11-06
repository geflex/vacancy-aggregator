import { Accordion, ActionIcon, Alert, Anchor, Badge, Button, Card, Center, Checkbox, Group, Loader, MultiSelect, NumberInput, SegmentedControl, Select, Stack, Switch, Text, TextInput, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconArrowBackUp, IconCamera, IconChevronDown, IconChevronRight, IconCode, IconCopy, IconDownload, IconExternalLink, IconFileTypography, IconHistory, IconLinkOff, IconPencil } from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { useCvProfile, useCvMatches, useCvTemplates, useCvVacancySkills, useCvVariant, useCvVariants, usePatchCvVariant, useSetCvOverrides, useSkills, useVariantDivergence } from '../api/hooks'
import type { CvAchievement, CvCompany, CvEngine, CvOverrides, CvProfileDocument, CvSkillOptions, CvText, CvVacancySkill, CvVariantDetail } from '../api/types'
import { BiText, FilenameHint, ItemActions, SubstitutionsHint } from '../components/cv/fields'
import { CvPreview } from '../components/cv/Preview'
import { SkillOptionsTable } from '../components/cv/SkillOptionsTable'
import { SortableSkills } from '../components/cv/SortableSkills'
import { ContactIcon } from '../components/cv/ContactIcon'
import { CopyVariantModal } from '../components/cv/CopyVariantModal'
import { CreateDocumentModal } from '../components/cv/CreateDocumentModal'
import { RebaseModal } from '../components/cv/Divergence'
import { PageHeader } from '../components/PageHeader'
import { MatchBadge } from '../components/MatchBadge'
import { SplitView } from '../components/SplitView'
import { contactKindLabel } from '../lib/contacts'
import { LANGS, LEVELS, getPath, isEmptyText, merge, moved, setPath, textOf } from '../lib/cv'
import { formatDate } from '../lib/format'
import { optionKey, shownName, skillKey, skillOptions } from '../lib/skills'
import { type MentionCompany, projectName, skillMentions } from '../lib/skillMentions'

type Ctx = {
  variant: CvVariantDetail
  profile: CvProfileDocument
  effective: CvOverrides
  /** The variant's own value at the path (undefined — inherited). */
  own: (path: string[]) => unknown
  inheritedAt: (path: string[]) => unknown
  set: (path: string[], value: unknown) => void
  /** Several paths in one request. */
  setMany: (entries: [string[], unknown][]) => void
  /** Any change of the own overrides, on top of the latest (even unsaved) ones. */
  change: (fn: (own: CvOverrides) => CvOverrides) => void
}

/** A variant: its choices over the profile, with the preview (spec 009 §4, §10). */
export function CvVariantPage() {
  const id = Number(useParams().id)
  const variant = useCvVariant(id)
  const profile = useCvProfile()
  const change = useSetCvOverrides(id)
  if (variant.isPending || profile.isPending) return <Center py="xl"><Loader /></Center>
  if (!variant.data || !profile.data) return <Alert color="red">Вариант не найден</Alert>
  const v = variant.data
  const ctx: Ctx = {
    variant: v,
    profile: v.profile ?? profile.data.document, // a pinned variant — its version (spec 017 §5.3)
    effective: merge(v.inherited, v.own),
    own: (path) => getPath(v.own, path),
    inheritedAt: (path) => getPath(v.inherited, path),
    set: (path, value) => change((own) => setPath(own, path, value)),
    setMany: (entries) => change((own) => entries.reduce((o, [path, value]) => setPath(o, path, value), own)),
    change,
  }
  return (
    <>
      <PageHeader>{`Резюме: ${v.name}`}</PageHeader>
      <SplitView className="vacancy-split">
        <div className="vacancy-split-main" style={{ flex: 5 }}>
        <Stack gap="sm">
          <VariantHeader ctx={ctx} />
          {v.profile_version && <PinnedBanner variant={v} />}
          <Issues ctx={ctx} />
          {v.vacancy && <VacancySkills ctx={ctx} />}
          <Accordion multiple variant="separated" defaultValue={['experience', 'skills']}>
            <Section value="head" title="Заголовок и «О себе»"><HeadSection ctx={ctx} /></Section>
            <Section value="experience" title="Опыт"><ExperienceSection ctx={ctx} /></Section>
            <Section value="skills" title="Навыки"><SkillsSection ctx={ctx} /></Section>
            <Section value="other" title="Образование, языки, контакты"><OtherSection ctx={ctx} /></Section>
            <Section value="layout" title="Вёрстка"><LayoutSection ctx={ctx} /></Section>
          </Accordion>
        </Stack>
        </div>
        <VariantPreview id={id} version={`${variant.dataUpdatedAt}-${profile.dataUpdatedAt}`} />
      </SplitView>
    </>
  )
}

const PREVIEW_MODES = [
  { value: 'pdf', label: 'PDF', path: 'preview' },
  { value: 'markdown', label: 'Markdown', path: 'markdown' },
  { value: 'text', label: 'TXT', path: 'text' },
] as const
type PreviewMode = (typeof PREVIEW_MODES)[number]['value']
const PREVIEW_MODE = 'cv-preview-mode'

/** The preview, or the resume as Markdown / TXT, by the «PDF / Markdown / TXT» switch
 * (spec 010 §4.1). */
function VariantPreview({ id, version }: { id: number; version: string }) {
  const [mode, setMode] = useState<PreviewMode>(() => {
    try {
      const saved = localStorage.getItem(PREVIEW_MODE)
      return PREVIEW_MODES.find((m) => m.value === saved)?.value ?? 'pdf'
    } catch {
      return 'pdf'
    }
  })
  const current = PREVIEW_MODES.find((m) => m.value === mode)!
  const choose = (value: string) => {
    const next = value as PreviewMode
    setMode(next)
    try {
      localStorage.setItem(PREVIEW_MODE, next)
    } catch {
      /* storage blocked: the choice lasts until reload */
    }
  }
  return (
    <div className="vacancy-split-side" style={{ flex: 6, display: 'flex', flexDirection: 'column', gap: 8 }}>
      <SegmentedControl size="xs" value={mode} onChange={choose} style={{ alignSelf: 'flex-start' }}
        data={PREVIEW_MODES.map(({ value, label }) => ({ value, label }))} />
      <CvPreview key={mode} url={`/api/cv/variants/${id}/${current.path}`} version={version} text={mode !== 'pdf'} />
    </div>
  )
}

function Section({ value, title, children }: { value: string; title: string; children: ReactNode }) {
  return (
    <Accordion.Item value={value}>
      <Accordion.Control><Text fw={500}>{title}</Text></Accordion.Control>
      <Accordion.Panel>{children}</Accordion.Panel>
    </Accordion.Item>
  )
}

/** «Переопределено» + «Вернуть к основе» for a path of the variant's own overrides. */
function Reset({ ctx, path }: { ctx: Ctx; path: string[] }) {
  if (ctx.own(path) === undefined) return null
  return (
    <Tooltip label={ctx.variant.parent_id ? 'Переопределено — вернуть к родителю' : 'Переопределено — вернуть к профилю'}>
      <ActionIcon size="xs" variant="subtle" color="orange" onClick={() => ctx.set(path, undefined)}>
        <IconArrowBackUp size={14} />
      </ActionIcon>
    </Tooltip>
  )
}

/** A pinned variant: built on an old profile version, with «Перенести» (spec 017 §5.3, §6). */
function PinnedBanner({ variant }: { variant: CvVariantDetail }) {
  const divergence = useVariantDivergence(variant.id)
  const [rebasing, setRebasing] = useState(false)
  const version = variant.profile_version!
  const count = divergence.data?.count
  return (
    <Alert color="yellow" p="sm" icon={<IconHistory size={18} />}>
      <Group justify="space-between" gap="xs">
        <Text size="sm">
          Построен на профиле версии {version.number} от {formatDate(version.created_at)}
          {variant.root_id !== variant.id ? ' (как его корень)' : ''} — правки профиля сюда не попадают.
          {count === undefined ? '' : count ? ` В текущем профиле изменений для этого резюме: ${count}.` : ' Резюме на текущем профиле будет таким же.'}
        </Text>
        <Button size="xs" variant="light" color="yellow" onClick={() => setRebasing(true)}>Перенести на текущий профиль</Button>
      </Group>
      <RebaseModal variantId={variant.id} opened={rebasing} onClose={() => setRebasing(false)} />
    </Alert>
  )
}

function VariantHeader({ ctx }: { ctx: Ctx }) {
  const v = ctx.variant
  const patch = usePatchCvVariant(v.id)
  const variants = useCvVariants().data ?? []
  const navigate = useNavigate()
  const [copying, setCopying] = useState(false)
  const [tex, setTex] = useState(false)
  const [name, setName] = useState(v.name)
  const [savedName, setSavedName] = useState(v.name)
  const [editingName, setEditingName] = useState(false)
  if (!editingName && savedName !== v.name) {
    setSavedName(v.name)
    setName(v.name)
  }
  // A parent cannot be the variant itself or its descendant.
  const descendants = new Set<number>([v.id])
  for (let grew = true; grew; ) {
    grew = false
    for (const x of variants) if (x.parent_id !== null && descendants.has(x.parent_id) && !descendants.has(x.id)) { descendants.add(x.id); grew = true }
  }
  const detach = () =>
    modals.openConfirmModal({
      title: 'Отвязать от родителя?',
      children: <Text size="sm">Всё унаследованное станет собственным; правки родителя больше не будут видны в этом варианте.</Text>,
      labels: { confirm: 'Отвязать', cancel: 'Отмена' },
      onConfirm: () => patch.mutate({ detach: true }),
    })
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Group gap="xs" align="flex-end">
          <TextInput label="Название" value={name} onChange={(e) => setName(e.currentTarget.value)} style={{ flex: 1 }}
            onFocus={() => setEditingName(true)}
            onBlur={() => {
              setEditingName(false)
              if (name.trim() && name !== v.name) patch.mutate({ name })
            }} />
          <Select label="Родитель" allowDeselect={false} w={240}
            value={v.parent_id ? String(v.parent_id) : v.parent_snapshot ? `s:${v.parent_snapshot.id}` : 'profile'}
            data={[
              ...(v.parent_snapshot ? [{ value: `s:${v.parent_snapshot.id}`, label: `Снимок «${v.parent_snapshot.name}»` }] : []),
              { value: 'profile', label: 'Профиль' },
              ...variants.filter((x) => !descendants.has(x.id)).map((x) => ({ value: String(x.id), label: x.name })),
            ]}
            onChange={(p) => {
              if (p?.startsWith('s:')) return
              const change = () => patch.mutate({ parent_id: p === 'profile' || !p ? null : Number(p) })
              if (!v.parent_snapshot && !v.profile_version) return change()
              modals.openConfirmModal({
                title: 'Сменить основу?',
                children: <Text size="sm">Вариант перестанет наследовать снимок и будет строиться на текущем профиле — резюме может измениться. Сохранить результат — «Отвязать».</Text>,
                labels: { confirm: 'Сменить', cancel: 'Отмена' },
                onConfirm: change,
              })
            }} />
          {(v.parent_id || v.parent_snapshot) && <Tooltip label="Отвязать от родителя"><ActionIcon variant="default" size="lg" onClick={detach}><IconLinkOff size={16} /></ActionIcon></Tooltip>}
        </Group>
        <Group gap="md" align="center">
          <Group gap={4}>
            <SegmentedControl size="xs" data={LANGS} value={ctx.effective.lang ?? 'ru'} onChange={(lang) => ctx.set(['lang'], lang)} />
            <Reset ctx={ctx} path={['lang']} />
          </Group>
          <Group gap={4}>
            <SegmentedControl size="xs" data={LEVELS} value={ctx.effective.level ?? 'senior'} onChange={(level) => ctx.set(['level'], level)} />
            <Reset ctx={ctx} path={['level']} />
          </Group>
          <Button size="xs" component="a" href={`/api/cv/variants/${v.id}/pdf`} leftSection={<IconDownload size={14} />}
            disabled={v.errors > 0}>PDF</Button>
          <Button size="xs" variant="subtle" component="a" target="_blank" href={`/api/cv/variants/${v.id}/pdf?download=false`}
            leftSection={<IconExternalLink size={14} />} disabled={v.errors > 0}>Открыть PDF</Button>
          <Button size="xs" variant="subtle" component="a" href={`/api/cv/variants/${v.id}/source`}
            leftSection={<IconCode size={14} />} disabled={v.errors > 0}>Исходник</Button>
        </Group>
        <Group gap="xs">
          <Text size="sm" c="dimmed">Вакансия:</Text>
          {v.vacancy ? (
            <>
              <Anchor component={Link} to={`/vacancies/${v.vacancy.id}`} size="sm">
                {v.vacancy.company ? `${v.vacancy.company} — ` : ''}{v.vacancy.title}
              </Anchor>
              <Button size="compact-xs" variant="subtle" color="gray" onClick={() => patch.mutate({ vacancy_id: null })}>отвязать</Button>
            </>
          ) : (
            <Text size="sm" c="dimmed">не привязана (привязать — «Резюме под вакансию» в карточке вакансии)</Text>
          )}
          <Text size="sm" c="dimmed" ml="auto">Файл: {v.resolution.cv.layout.filename}</Text>
          <Button size="compact-xs" variant="subtle" leftSection={<IconCopy size={12} />} onClick={() => setCopying(true)}>Копировать</Button>
          <Button size="compact-xs" variant="subtle" color="violet" leftSection={<IconFileTypography size={12} />}
            disabled={v.errors > 0} onClick={() => setTex(true)}>Править как TeX</Button>
          <Button size="compact-xs" variant="subtle" leftSection={<IconCamera size={12} />} component={Link}
            to={`/cv?view=list&kinds=snapshot&base_id=${v.id}`}>Снимки</Button>
          <Button size="compact-xs" variant="subtle" onClick={() => navigate('/cv')}>Все резюме</Button>
          <CopyVariantModal source={{ id: v.id, name: v.name }} opened={copying} onClose={() => setCopying(false)} />
          <CreateDocumentModal source={{ origin: 'variant', id: v.id, name: v.name }} opened={tex} onClose={() => setTex(false)}
            vacancy={v.vacancy ? { id: v.vacancy.id, name: `${v.name} (TeX)` } : undefined} />
        </Group>
      </Stack>
    </Card>
  )
}

function Issues({ ctx }: { ctx: Ctx }) {
  const issues = ctx.variant.resolution.issues
  if (!issues.length) return null
  const errors = issues.filter((i) => i.severity === 'error')
  const warnings = issues.filter((i) => i.severity === 'warning')
  /** An orphan's path in the overrides: `orphan:companies.<id>[.achievements.<id>]`. */
  const orphanPath = (ref: string) => ref.slice('orphan:'.length).split('.')
  return (
    <Stack gap={4}>
      {errors.length > 0 && (
        <Alert color="red" py="xs" title={`Ошибки (${errors.length}) — PDF не собирается`}>
          {errors.map((i, n) => (
            <Group key={n} gap="xs">
              <Text size="sm">{i.message}</Text>
              {i.ref.startsWith('orphan:') && ctx.own(orphanPath(i.ref)) !== undefined && (
                <Button size="compact-xs" variant="white" color="red" onClick={() => ctx.set(orphanPath(i.ref), undefined)}>убрать</Button>
              )}
            </Group>
          ))}
        </Alert>
      )}
      {warnings.length > 0 && (
        <Alert color="yellow" py="xs" title={`Предупреждения (${warnings.length})`}>
          {warnings.map((i, n) => <Text key={n} size="sm">{i.message}</Text>)}
        </Alert>
      )}
    </Stack>
  )
}

const STATUS: Record<CvVacancySkill['status'], { label: string; color: string }> = {
  in_cv: { label: 'в резюме', color: 'green' },
  hidden: { label: 'скрыт', color: 'orange' },
  core: { label: 'без упоминания', color: 'teal' },
  in_profile: { label: 'есть в профиле', color: 'blue' },
  none: { label: 'нет опыта', color: 'gray' },
}
const REASONS: Record<string, string> = {
  hidden: 'скрыт в навыках',
  stack_hidden: 'скрыт в стеках',
  removed: 'убран из стека',
  no_category: 'нет группы в профиле',
  excluded: 'исключён полностью',
}

function VacancySkills({ ctx }: { ctx: Ctx }) {
  const v = ctx.variant
  const skills = useCvVacancySkills(v.id, !!v.vacancy)
  // Refetched after every saved edit of the variant (spec 011 §6.6).
  const match = useCvMatches(v.vacancy?.id).data?.variants.find((m) => m.variant_id === v.id)?.match ?? null
  /** Un-hide in «Навыки» and stacks: an own `false` over an inherited `true`, else no key. */
  const show = (name: string) => (own: CvOverrides) => {
    const base = skillOptions(name, ctx.profile.skill_options, v.inherited.skills)
    const k = optionKey(own.skills, name) ?? name
    for (const f of ['hide_in_skills', 'hide_in_stacks', 'exclude'] as const) own = setPath(own, ['skills', k, f], base[f] ? false : undefined)
    return own
  }
  return (
    <Card withBorder>
      <Group gap="xs" mb={4}>
        <Text fw={500}>Навыки вакансии</Text>
        <MatchBadge match={match} />
      </Group>
      {skills.isPending ? <Loader size="xs" /> : !skills.data?.length ? (
        <Text size="sm" c="dimmed">У вакансии нет навыков.</Text>
      ) : (
        <Stack gap={4}>
          {skills.data.map((s) => (
            <Group key={s.name} gap="xs">
              <Badge color={STATUS[s.status].color} variant="light" w={150}>{STATUS[s.status].label}</Badge>
              <Text size="sm">{s.name}</Text>
              {s.reasons.length > 0 && <Text size="xs" c="dimmed">{s.reasons.map((r) => REASONS[r]).join(', ')}</Text>}
              {s.status === 'hidden' && (['hidden', 'stack_hidden', 'excluded'] as const).some((r) => s.reasons.includes(r)) && (
                <Button size="compact-xs" variant="subtle" onClick={() => ctx.change(show(s.name))}>показать</Button>
              )}
              {s.status === 'none' && (
                <Tooltip label="Навык без упоминания: в мэтче — без лет; показать в «Навыках» — в настройках навыков">
                  <Button size="compact-xs" variant="subtle" color="teal" onClick={() => ctx.set(['core_skills', s.name], true)}>
                    добавить без упоминания
                  </Button>
                </Tooltip>
              )}
            </Group>
          ))}
        </Stack>
      )}
    </Card>
  )
}

/** A text override: the base value as the placeholder, saved on leaving the field. */
function TextOverride({ ctx, path, base, label, multiline, description }: {
  ctx: Ctx
  path: string[]
  base: CvText | null | undefined
  label: ReactNode
  multiline?: boolean
  description?: ReactNode
}) {
  const stored = (ctx.own(path) as CvText | undefined) ?? {}
  const [value, setValue] = useState<CvText>(stored)
  const storedJson = JSON.stringify(stored)
  const [seen, setSeen] = useState(storedJson)
  // Not while typing: an answer to an earlier save would take back what is typed since.
  const [focused, setFocused] = useState(false)
  if (!focused && seen !== storedJson) {
    setSeen(storedJson)
    setValue(stored)
  }
  const inherited = ctx.inheritedAt(path) as CvText | undefined
  const placeholder = merge(base ?? {}, inherited ?? {})
  return (
    <div>
      <Group gap={4} mb={2}>
        <Text size="sm" fw={500}>{label}</Text>
        <Reset ctx={ctx} path={path} />
      </Group>
      <div
        onFocus={() => setFocused(true)}
        onBlur={(e) => {
          if (e.currentTarget.contains(e.relatedTarget as Node)) return
          setFocused(false)
          if (JSON.stringify(value) !== storedJson) ctx.set(path, isEmptyText(value) ? undefined : value)
        }}>
        <BiText value={value} onChange={setValue} multiline={multiline} description={description}
          placeholder={{ ru: textOf(placeholder, 'ru'), en: textOf(placeholder, 'en') }} />
      </div>
    </div>
  )
}

function HeadSection({ ctx }: { ctx: Ctx }) {
  const level = ctx.effective.level ?? 'senior'
  const p = ctx.profile
  const about = isEmptyText(p.about_by_level[level]) ? p.about : p.about_by_level[level]
  return (
    <Stack gap="sm">
      <TextOverride ctx={ctx} path={['title']} base={p.levels[level].title} label="Заголовок" description={<SubstitutionsHint />} />
      <TextOverride ctx={ctx} path={['about']} base={about} label="«О себе»" multiline description={<SubstitutionsHint />} />
    </Stack>
  )
}

/** In / out of the resume over the automatic choice: a click flips it; back to auto — no override. */
function Include({ ctx, path, element, label }: { ctx: Ctx; path: string[]; element: string; label: ReactNode }) {
  const state = ctx.variant.resolution.elements[element] ?? { included: true, auto: true }
  const manual = state.included !== state.auto
  const flip = () => {
    const next = !state.included
    ctx.set([...path, 'include'], next === state.auto && ctx.inheritedAt([...path, 'include']) === undefined ? undefined : next)
  }
  return (
    <Group gap={4} wrap="nowrap" align="flex-start" style={{ flex: 1, minWidth: 0 }}>
      <Checkbox size="xs" mt={3} checked={state.included} onChange={flip}
        color={manual ? 'orange' : undefined}
        title={manual ? (state.included ? 'Включено вручную' : 'Исключено вручную') : 'Автоматически'} />
      <div style={{ flex: 1, minWidth: 0, opacity: state.included ? 1 : 0.5 }}>{label}</div>
      <Reset ctx={ctx} path={[...path, 'include']} />
    </Group>
  )
}

function companiesInOrder(ctx: Ctx): CvCompany[] {
  const order = ctx.effective.company_order ?? []
  const byId = new Map(ctx.profile.companies.map((c) => [c.id, c]))
  const first = order.map((id) => byId.get(id)).filter((c): c is CvCompany => !!c)
  const rest = ctx.profile.companies.filter((c) => !first.includes(c)).sort((a, b) => b.start.localeCompare(a.start))
  return [...first, ...rest]
}

/** «Показывать проекты» and «Группировать по проектам» — in «Опыт» and in «Вёрстка», the same
 * values (spec 010 §5). Grouping is off while projects are hidden. */
function ProjectSwitches({ ctx }: { ctx: Ctx }) {
  const shown = ctx.effective.show_projects !== false
  return (
    <>
      <Group gap={4}>
        <Switch size="xs" label="Показывать проекты" checked={shown}
          onChange={(e) => ctx.set(['show_projects'], e.currentTarget.checked)} />
        <Reset ctx={ctx} path={['show_projects']} />
      </Group>
      <Group gap={4}>
        <Tooltip label="Включите «Показывать проекты»" disabled={shown}>
          <Switch size="xs" label="Группировать по проектам" disabled={!shown}
            checked={shown && ctx.effective.layout?.group_by_project === true}
            onChange={(e) => ctx.set(['layout', 'group_by_project'], e.currentTarget.checked)} />
        </Tooltip>
        <Reset ctx={ctx} path={['layout', 'group_by_project']} />
      </Group>
    </>
  )
}

function ExperienceSection({ ctx }: { ctx: Ctx }) {
  const companies = companiesInOrder(ctx)
  // Companies are collapsed by default (spec 011 §4).
  const [open, setOpen] = useState<Set<string>>(new Set())
  const toggle = (id: string) => setOpen((o) => (o.has(id) ? new Set([...o].filter((x) => x !== id)) : new Set([...o, id])))
  return (
    <Stack gap="sm">
      <Group gap="md">
        <ProjectSwitches ctx={ctx} />
        <Button size="compact-xs" variant="subtle" ml="auto" onClick={() => setOpen(new Set(companies.map((c) => c.id)))}>Развернуть все</Button>
        <Button size="compact-xs" variant="subtle" onClick={() => setOpen(new Set())}>Свернуть все</Button>
      </Group>
      {companies.map((c, i) => (
        <CompanyEditor key={c.id} ctx={ctx} company={c} opened={open.has(c.id)} onToggle={() => toggle(c.id)}
          actions={<ItemActions index={i} count={companies.length}
            onMove={(a, b) => ctx.set(['company_order'], moved(companies, a, b).map((x) => x.id))} />} />
      ))}
      <Group gap={4}><Text size="xs" c="dimmed">Порядок компаний</Text><Reset ctx={ctx} path={['company_order']} /></Group>
    </Stack>
  )
}

function CompanyEditor({ ctx, company: c, opened, onToggle, actions }: {
  ctx: Ctx
  company: CvCompany
  opened: boolean
  onToggle: () => void
  actions: ReactNode
}) {
  const base = ['companies', c.id]
  const ref = `companies.${c.id}`
  const resolved = ctx.variant.resolution.cv.companies.find((x) => x.id === c.id)
  const override = ctx.effective.companies?.[c.id] ?? {}
  const skillNames = (useSkills().data?.skills ?? []).filter((s) => !s.not_skill).map((s) => s.name)
  const [editing, setEditing] = useState<string | null>(null)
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
  const achievements = [
    ...order.map((id) => c.achievements.find((a) => a.id === id)).filter((a) => !!a),
    ...c.achievements.filter((a) => !order.includes(a.id)),
  ]
  const lang = ctx.effective.lang ?? 'ru'
  const errors = ctx.variant.resolution.issues.filter((i) => i.severity === 'error' && (i.ref === ref || i.ref.startsWith(`${ref}.`)))
  // What the variant changed in the company, besides including it and the page break.
  const changed = Object.keys(override).some((k) => !['include', 'page_break'].includes(k))
  return (
    <Card withBorder padding="sm" style={errors.length ? { borderColor: 'var(--mantine-color-red-6)' } : undefined}>
      <Stack gap={6}>
        <Group justify="space-between" wrap="nowrap">
          <Group gap={4} wrap="nowrap" style={{ flex: 1, minWidth: 0 }}>
            <ActionIcon size="sm" variant="subtle" color="gray" onClick={onToggle} title={opened ? 'Свернуть' : 'Развернуть'}>
              {opened ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
            </ActionIcon>
            <Include ctx={ctx} path={base} element={ref} label={
              <Text fw={600} c={errors.length ? 'red' : undefined} style={{ cursor: 'pointer' }} onClick={onToggle}>
                {c.name} <Text span size="sm" c="dimmed">{resolved ? `${resolved.position} · ${resolved.dates}` : ''}</Text>
                {override.page_break === true && <Badge size="xs" ml={6} variant="light" color="gray">разрыв страницы</Badge>}
                {changed && <Badge size="xs" ml={6} variant="light" color="orange">переопределено</Badge>}
                {!opened && errors.length > 0 && <Badge size="xs" ml={6} variant="light" color="red">ошибки: {errors.length}</Badge>}
              </Text>
            } />
          </Group>
          {actions}
        </Group>
        {opened && resolved && (
          <>
            <Group gap="xs">
              <Select size="xs" w={200} placeholder="Должность: авто" clearable value={override.position ?? null}
                data={c.positions.map((p) => ({ value: p.level, label: LEVELS.find((l) => l.value === p.level)?.label ?? p.level }))}
                onChange={(v) => ctx.set([...base, 'position'], v ?? undefined)} />
              <Checkbox size="xs" label="Разрыв страницы перед компанией" checked={override.page_break === true}
                onChange={(e) => ctx.set([...base, 'page_break'],
                  e.currentTarget.checked ? true : ctx.inheritedAt([...base, 'page_break']) === true ? false : undefined)} />
            </Group>
            {ctx.effective.show_projects !== false && c.projects.map((p) => (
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
                        {a.skills.map((s) => <Badge key={s} size="xs" ml={4} variant="outline">{s}</Badge>)}
                        {own && !isEmptyText(own) && <Badge size="xs" ml={4} color="orange" variant="light">свой текст</Badge>}
                      </Text>
                    } />
                    <Tooltip label="Свой текст в этом варианте">
                      <ActionIcon size="sm" variant="subtle" onClick={() => setEditing(editing === a.id ? null : a.id)}><IconPencil size={14} /></ActionIcon>
                    </Tooltip>
                    <ItemActions index={i} count={achievements.length}
                      onMove={(x, y) => ctx.set([...base, 'achievement_order'], moved(achievements, x, y).map((z) => z.id))} />
                  </Group>
                  {editing === a.id && <TextOverride ctx={ctx} path={[...aPath, 'text']} base={a.text} label="Текст достижения" multiline />}
                </Stack>
              )
            })}
            <Group gap={4} wrap="nowrap" align="flex-start">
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
            </Group>
          </>
        )}
      </Stack>
    </Card>
  )
}

/** A {skill: bool} override as a list: what is on in the effective value. */
const onKeys = (map: Record<string, boolean> | undefined) => Object.entries(map ?? {}).filter(([, on]) => on).map(([k]) => k)

function SkillsSection({ ctx }: { ctx: Ctx }) {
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
  // «Порядок в группах» with the hidden skills too, greyed like in the stacks (spec 018 §6.2): the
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
  const groups = ctx.profile.skill_categories
    .map((cat) => {
      const first = new Map((ctx.effective.skill_order?.[cat.id] ?? []).map((s, i) => [skillKey(s), i]))
      const at = new Map(cat.skills.map((s, i) => [skillKey(s), i]))
      const skills = [...at.keys()]
        .filter((k) => members.has(k))
        .sort((a, b) => (first.get(a) ?? 1e9) - (first.get(b) ?? 1e9) || at.get(a)! - at.get(b)!)
        .map((k) => members.get(k)!)
      return { id: cat.id, name: cat.name[lang] || cat.name.ru || cat.id, skills }
    })
    .filter((g) => g.skills.length)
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
        achievements: c.achievements.filter(on),
        projects: new Map(c.projects.map((p) => [p.id, projectName(p.text, lang)])),
      }
    })
  const hiddenInSkills = (s: string) => {
    const o = optionsOf(s)
    return !!o.exclude || (outside.has(skillKey(s)) ? o.hide_in_skills !== false : !!o.hide_in_skills)
  }
  return (
    <Stack gap="sm">
      <div>
        <Text size="sm" fw={500}>Настройки навыков</Text>
        <Text size="xs" c="dimmed" mb={4}>
          По умолчанию — из профиля и родителя; свои значения варианта отмечены оранжевым.
        </Text>
        <SkillOptionsTable skills={[...rows.values()]}
          value={(s) => skillOptions(s, ctx.profile.skill_options, v.inherited.skills, v.own.skills)}
          own={ownOf} onChange={setOption} mentions={(s) => skillMentions(s, mentionCompanies, ctx.profile.skill_categories, lang)} onReset={(s) => ctx.set(['skills', optionKey(v.own.skills, s) ?? s], undefined)}
          unmentioned={unmentioned}
          addOptions={skillNames.filter((s) => !inStacks.has(skillKey(s)) && !core.some((x) => skillKey(x) === skillKey(s)))}
          onAdd={(s) => setMap('core_skills', [...core, s], ctx.profile.core_skills)}
          onRemove={(s) => setMap('core_skills', core.filter((x) => skillKey(x) !== skillKey(s)), ctx.profile.core_skills)} />
        <Reset ctx={ctx} path={['core_skills']} />
      </div>
      <Text size="sm" fw={500}>Порядок в группах</Text>
      <Text size="xs" c="dimmed" mt={-8}>Перетащите навык, чтобы поменять порядок</Text>
      {groups.map((g) => (
        <div key={g.id}>
          <Group gap={4}><Text size="sm" c="dimmed">{g.name}</Text><Reset ctx={ctx} path={['skill_order', g.id]} /></Group>
          <SortableSkills skills={g.skills} onReorder={(next) => ctx.set(['skill_order', g.id], next)}
            label={(s) => {
              const o = optionsOf(s)
              const mark = o.exclude ? ' (исключён)' : hiddenInSkills(s) ? ' (скрыт в навыках)' : ''
              return `${shownName(s, o)}${mark}`
            }}
            color={(s) => (hiddenInSkills(s) ? 'dimmed' : outside.has(skillKey(s)) ? 'teal.8' : undefined)} />
        </div>
      ))}
    </Stack>
  )
}

function OtherSection({ ctx }: { ctx: Ctx }) {
  const lang = ctx.effective.lang ?? 'ru'
  const p = ctx.profile
  return (
    <Stack gap="xs">
      <Text size="sm" fw={500}>Образование</Text>
      {p.education.map((e) => (
        <Include key={e.id} ctx={ctx} path={['education', e.id]} element={`education.${e.id}`}
          label={<Text size="sm">{textOf(e.name, lang)} {e.start ? `${e.start}–` : ''}{e.end}</Text>} />
      ))}
      <Text size="sm" fw={500} mt="xs">Языки</Text>
      {p.languages.map((l) => (
        <Stack key={l.id} gap={2}>
          <Include ctx={ctx} path={['languages', l.id]} element={`languages.${l.id}`}
            label={<Text size="sm">{textOf(l.name, lang)} – {textOf(l.level, lang)}</Text>} />
          <div style={{ paddingLeft: 24 }}>
            <TextOverride ctx={ctx} path={['languages', l.id, 'level']} base={l.level} label={<Text size="xs">Уровень в этом варианте</Text>} />
          </div>
        </Stack>
      ))}
      <Text size="sm" fw={500} mt="xs">Контакты</Text>
      {p.contacts.map((c) => (
        <Include key={c.id} ctx={ctx} path={['contacts', c.id]} element={`contacts.${c.id}`} label={
          <Group gap={6} wrap="nowrap">
            <ContactIcon kind={c.kind} />
            <Text size="sm">{c.label}</Text>
            <Text size="xs" c="dimmed">{contactKindLabel(c.kind)}</Text>
            {c.off_by_default && <Text size="xs" c="dimmed">· в профиле выключен по умолчанию</Text>}
          </Group>
        } />
      ))}
    </Stack>
  )
}

function LayoutSection({ ctx }: { ctx: Ctx }) {
  const layout = ctx.effective.layout ?? {}
  const [filename, setFilename] = useState(layout.filename ?? '')
  const [seen, setSeen] = useState(layout.filename)
  const [editingFilename, setEditingFilename] = useState(false)
  if (!editingFilename && seen !== layout.filename) {
    setSeen(layout.filename)
    setFilename(layout.filename ?? '')
  }
  const templates = useCvTemplates().data ?? []
  const resolved = ctx.variant.resolution.cv.layout
  const template = resolved.template
  const options = (engine: CvEngine) => templates.filter((t) => t.engine === engine).map((t) => ({ value: t.id, label: t.name }))
  const sections = [
    { value: 'experience', label: 'Опыт' },
    { value: 'education', label: 'Образование' },
    { value: 'skills', label: 'Навыки' },
    { value: 'languages', label: 'Языки' },
  ] as const
  // Breaks before companies (also the checkbox in a company's card) and before sections (spec 010 §7.2).
  const companies = companiesInOrder(ctx).filter((c) => ctx.variant.resolution.cv.companies.some((r) => r.id === c.id))
  const breaks = [
    ...companies.filter((c) => ctx.effective.companies?.[c.id]?.page_break === true).map((c) => `company:${c.id}`),
    ...sections.filter((s) => layout.section_breaks?.[s.value] === true).map((s) => `section:${s.value}`),
  ]
  const setBreaks = (next: string[]) => {
    const value = (path: string[], on: boolean) => (on ? true : ctx.inheritedAt(path) === true ? false : undefined)
    ctx.setMany([
      ...companies.map((c): [string[], unknown] => {
        const path = ['companies', c.id, 'page_break']
        return [path, value(path, next.includes(`company:${c.id}`))]
      }),
      ...sections.map((s): [string[], unknown] => {
        const path = ['layout', 'section_breaks', s.value]
        return [path, value(path, next.includes(`section:${s.value}`))]
      }),
    ])
  }
  return (
    <Stack gap="sm">
      <Group gap={4} align="flex-end">
        <Select size="xs" label="Шаблон PDF" w={320} allowDeselect={false} value={template}
          description={<>Движок — LaTeX или HTML; свои шаблоны — в <Anchor component={Link} to="/cv/templates" size="xs">«Шаблонах»</Anchor></>}
          data={[{ group: 'LaTeX', items: options('latex') }, { group: 'HTML', items: options('html') }]}
          onChange={(t) => ctx.set(['layout', 'template'], t)} />
        <Reset ctx={ctx} path={['layout', 'template']} />
      </Group>
      <Group gap="md" align="flex-end">
        <Group gap={4} align="flex-end">
          <Select size="xs" label="Шаблон Markdown" w={250} allowDeselect={false} value={resolved.markdown_template}
            data={options('markdown')} onChange={(t) => ctx.set(['layout', 'markdown_template'], t)} />
          <Reset ctx={ctx} path={['layout', 'markdown_template']} />
        </Group>
        <Group gap={4} align="flex-end">
          <Select size="xs" label="Шаблон TXT" w={250} allowDeselect={false} value={resolved.text_template}
            data={options('text')} onChange={(t) => ctx.set(['layout', 'text_template'], t)} />
          <Reset ctx={ctx} path={['layout', 'text_template']} />
        </Group>
      </Group>
      <Group gap="md"><ProjectSwitches ctx={ctx} /></Group>
      <MultiSelect size="xs" label="Разрыв страницы перед" placeholder="—" clearable value={breaks} onChange={setBreaks}
        description="Перед компанией (как чекбокс в её карточке) или перед разделом"
        data={[
          { group: 'Компании', items: companies.map((c) => ({ value: `company:${c.id}`, label: c.name })) },
          { group: 'Разделы', items: sections.map((s) => ({ value: `section:${s.value}`, label: s.label })) },
        ]} />
      <Group gap={4}>
        <Switch size="xs" label="Выравнивание по ширине" checked={layout.justify !== false}
          onChange={(e) => ctx.set(['layout', 'justify'], e.currentTarget.checked)} />
        <Reset ctx={ctx} path={['layout', 'justify']} />
      </Group>
      <Group gap={4} align="flex-end">
        <Select size="xs" label="Формат дат" w={200} allowDeselect={false} value={layout.date_format ?? 'YYYY.MM'}
          data={[{ value: 'YYYY.MM', label: '2025.07' }, { value: 'MM.YYYY', label: '07.2025' }, { value: 'month', label: 'июль 2025' }]}
          onChange={(v) => ctx.set(['layout', 'date_format'], v)} />
        <Reset ctx={ctx} path={['layout', 'date_format']} />
      </Group>
      <Group gap={4} align="flex-end">
        <TextInput size="xs" label="Имя файла" w={360} placeholder="{name}_{grade}_Python" value={filename}
          description={<FilenameHint />}
          onChange={(e) => setFilename(e.currentTarget.value)}
          onFocus={() => setEditingFilename(true)}
          onBlur={() => {
            setEditingFilename(false)
            if (filename !== (layout.filename ?? '')) ctx.set(['layout', 'filename'], filename.trim() || undefined)
          }} />
        <Reset ctx={ctx} path={['layout', 'filename']} />
      </Group>
      <Group gap={4} align="flex-end">
        <NumberInput size="xs" label="Не больше страниц" w={160} min={1} value={layout.max_pages ?? ''}
          description="Предупреждение при экспорте"
          onChange={(v) => ctx.set(['layout', 'max_pages'], typeof v === 'number' ? v : undefined)} />
        <Reset ctx={ctx} path={['layout', 'max_pages']} />
      </Group>
    </Stack>
  )
}
