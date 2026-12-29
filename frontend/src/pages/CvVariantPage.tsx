import { PurposeButton } from '../components/cv/Purpose'
import {
  Accordion,
  ActionIcon,
  Alert,
  Anchor,
  Button,
  Card,
  Group,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import {
  IconArrowsLeftRight,
  IconCamera,
  IconCameraPlus,
  IconCode,
  IconCopy,
  IconExternalLink,
  IconFileTypography,
  IconGitBranch,
  IconHistory,
  IconLinkOff,
  IconSparkles,
} from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'
import { Link, useParams } from 'react-router'
import {
  useCvProfile,
  useCvVariant,
  useCvVariants,
  usePatchCvVariant,
  useSetCvOverrides,
  useVariantDivergence,
} from '../api/hooks'
import type { CvLang, CvOverrides, CvVariantDetail } from '../api/types'
import { CvPreview } from '../components/cv/Preview'
import { CopyVariantModal } from '../components/cv/CopyVariantModal'
import { CreateDocumentModal } from '../components/cv/CreateDocumentModal'
import { RebaseModal } from '../components/cv/Divergence'
import { TakeSnapshotModal } from '../components/cv/TakeSnapshotModal'
import { PageHeader } from '../components/PageHeader'
import { SplitView } from '../components/SplitView'
import { LANGS, getPath, merge, setPath } from '../lib/cv'
import { formatDate } from '../lib/format'
import { ExperienceSection } from '../components/cv/variant/ExperienceSection'
import { HeadSection, LayoutSection, OtherSection } from '../components/cv/variant/OtherSections'
import { SkillsSection } from '../components/cv/variant/SkillsSection'
import { VacancySkills } from '../components/cv/variant/VacancySkills'
import { Reset, Section } from '../components/cv/variant/common'
import { showsAny } from '../components/cv/variant/context'
import type { Ctx } from '../components/cv/variant/context'
import { EditsBadge } from '../components/cv/EditsBadge'
import { QueryStatus } from '../components/QueryStatus'

/** A variant: its choices over the profile, with the preview (spec 009 §4, §10). */
export function CvVariantPage() {
  const id = Number(useParams().id)
  const variant = useCvVariant(id)
  const profile = useCvProfile()
  const change = useSetCvOverrides(id)
  const [onlyEdits, setOnlyEdits] = useState(() => {
    try {
      return localStorage.getItem(ONLY_EDITS) === '1'
    } catch {
      return false
    }
  })
  const [seen, setSeen] = useState<{ id: number; own: CvOverrides } | null>(null)
  // The preview's own language (spec 033 §5.2): not the variant's, defaults to it.
  const [pickedLang, setPickedLang] = useState<CvLang | null>(null)
  const [langBase, setLangBase] = useState<CvLang | null>(null)
  if (variant.data === undefined) return <QueryStatus query={variant} />
  if (profile.data === undefined) return <QueryStatus query={profile} />
  if (!variant.data || !profile.data) return <Alert color="red">Вариант не найден</Alert>
  const v = variant.data
  // «Только правки» (spec 009 §10): what had own overrides when it was turned on stays in sight
  // until it is turned off, so a reset element does not vanish under the cursor. Taken when it is
  // turned on or the variant is opened with it on.
  if (onlyEdits && seen?.id !== v.id) setSeen({ id: v.id, own: v.own })
  const kept = onlyEdits ? (seen?.id === v.id ? seen.own : v.own) : null
  const shows = (path: string[]) => !kept || getPath(v.own, path) !== undefined || getPath(kept, path) !== undefined
  const ctx: Ctx = {
    variant: v,
    profile: v.profile ?? profile.data.document, // a pinned variant — its version (spec 017 §5.3)
    effective: merge(v.inherited, v.own),
    own: (path) => getPath(v.own, path),
    inheritedAt: (path) => getPath(v.inherited, path),
    set: (path, value) => change((own) => setPath(own, path, value)),
    setMany: (entries) => change((own) => entries.reduce((o, [path, value]) => setPath(o, path, value), own)),
    change,
    onlyEdits,
    shows,
  }
  const toggleOnlyEdits = (on: boolean) => {
    setOnlyEdits(on)
    setSeen(on ? { id: v.id, own: v.own } : null)
    try {
      localStorage.setItem(ONLY_EDITS, on ? '1' : '')
    } catch {
      /* storage blocked: the choice lasts until reload */
    }
  }
  const sections = SECTIONS.filter((section) => !onlyEdits || section.edited(ctx))
  const defaultLang = (ctx.effective.lang ?? 'ru') as CvLang
  if (langBase !== defaultLang) {
    setLangBase(defaultLang)
    setPickedLang(defaultLang)
  }
  const viewLang = pickedLang ?? defaultLang
  return (
    <>
      <PageHeader>{`Резюме: ${v.name}`}</PageHeader>
      <SplitView className="vacancy-split">
        <div className="vacancy-split-main" style={{ flex: 5 }}>
        <Stack gap="sm">
          <VariantHeader ctx={ctx} onOnlyEdits={toggleOnlyEdits} viewLang={viewLang} />
          {v.profile_version && <PinnedBanner variant={v} />}
          <Issues ctx={ctx} />
          {v.vacancy && <VacancySkills ctx={ctx} />}
          {/* With «Только правки» — only the sections with edits, all of them open. */}
          <Accordion key={onlyEdits ? 'edits' : 'all'} multiple variant="separated"
            defaultValue={onlyEdits ? sections.map((x) => x.value) : ['experience', 'skills']}>
            {sections.map(({ value, title, Body }) => <Section key={value} value={value} title={title}><Body ctx={ctx} /></Section>)}
          </Accordion>
          {sections.length === 0 && (
            <Text size="sm" c="dimmed" ta="center" py="md">Своих правок нет — всё унаследовано. Выключите «Только правки».</Text>
          )}
        </Stack>
        </div>
        <VariantPreview id={id} version={`${variant.dataUpdatedAt}-${profile.dataUpdatedAt}`} viewLang={viewLang} onViewLang={setPickedLang} />
      </SplitView>
    </>
  )
}

const ONLY_EDITS = 'cv-only-edits'

/** The editor's sections; `edited` — whether one has the variant's own overrides (for «Только
 * правки», spec 009 §10). */
const SECTIONS: { value: string; title: string; Body: (p: { ctx: Ctx }) => ReactNode; edited: (ctx: Ctx) => boolean }[] = [
  { value: 'head', title: 'Заголовок и «О себе»', Body: HeadSection, edited: (ctx) => showsAny(ctx, ['title'], ['about']) },
  {
    value: 'experience', title: 'Опыт', Body: ExperienceSection,
    edited: (ctx) => showsAny(ctx, ...ctx.profile.companies.map((c) => ['companies', c.id, 'show_projects']),
      ['layout', 'group_by_project'], ['company_order'], ['companies']),
  },
  {
    value: 'skills', title: 'Навыки', Body: SkillsSection,
    edited: (ctx) => showsAny(ctx, ['skills'], ['core_skills'], ['skill_order'], ['skill_categories'], ['category_order']),
  },
  {
    value: 'other', title: 'Образование, языки, контакты', Body: OtherSection,
    edited: (ctx) => showsAny(ctx, ['education'], ['languages'], ['contacts']),
  },
  {
    value: 'layout', title: 'Вёрстка', Body: LayoutSection,
    edited: (ctx) => showsAny(ctx, ['layout'], ...ctx.profile.companies.map((c) => ['companies', c.id, 'show_projects']), ...ctx.profile.companies.map((c) => ['companies', c.id, 'page_break'])),
  },
]

const PREVIEW_MODES = [
  { value: 'pdf', label: 'PDF', path: 'preview' },
  { value: 'markdown', label: 'Markdown', path: 'markdown' },
  { value: 'text', label: 'TXT', path: 'text' },
] as const
type PreviewMode = (typeof PREVIEW_MODES)[number]['value']
const PREVIEW_MODE = 'cv-preview-mode'

/** The preview, or the resume as Markdown / TXT, by the «PDF / Markdown / TXT» switch
 * (spec 010 §4.1). */
function VariantPreview({ id, version, viewLang, onViewLang }: {
  id: number
  version: string
  viewLang: CvLang
  onViewLang: (lang: CvLang) => void
}) {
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
      <Group gap="xs" style={{ alignSelf: 'flex-start' }}>
        <SegmentedControl size="xs" value={mode} onChange={choose}
          data={PREVIEW_MODES.map(({ value, label }) => ({ value, label }))} />
        {/* The view's language, not the variant's (spec 033 §5.2). */}
        <SegmentedControl size="xs" data={LANGS} value={viewLang} onChange={(l) => onViewLang(l as CvLang)} />
      </Group>
      <CvPreview key={`${mode}-${viewLang}`} url={`/api/cv/variants/${id}/${current.path}?lang=${viewLang}`} version={version} text={mode !== 'pdf'} />
    </div>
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

function VariantHeader({ ctx, onOnlyEdits, viewLang }: { ctx: Ctx; onOnlyEdits: (on: boolean) => void; viewLang: CvLang }) {
  const v = ctx.variant
  // Spec 037 §8: the tailoring page needs a vacancy and a resume without errors.
  const tailorReason = !v.vacancy
    ? 'Сначала привяжите вакансию'
    : v.errors > 0
      ? 'В варианте есть ошибки: исправьте их'
      : null
  const patch = usePatchCvVariant(v.id)
  const variants = useCvVariants().data ?? []
  const [copying, setCopying] = useState(false)
  const [heir, setHeir] = useState(false)
  const [taking, setTaking] = useState(false)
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
          <PurposeButton kind="variant" item={v} />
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
          <Group gap={6}>
            <EditsBadge count={v.edits} summary={v.edits_summary} />
            <Tooltip label="Нет своих правок — всё унаследовано" disabled={v.edits > 0 || ctx.onlyEdits}>
              <Switch size="xs" label="Только правки" checked={ctx.onlyEdits} disabled={!v.edits && !ctx.onlyEdits}
                onChange={(e) => onOnlyEdits(e.currentTarget.checked)} />
            </Tooltip>
          </Group>
          {/* Both open the file to look at, not to save it (spec 009 §10). */}
          <Button size="xs" component="a" target="_blank" href={`/api/cv/variants/${v.id}/pdf?download=false&lang=${viewLang}`}
            leftSection={<IconExternalLink size={14} />} disabled={v.errors > 0}>PDF</Button>
          <Button size="xs" variant="default" component="a" target="_blank" href={`/api/cv/variants/${v.id}/source?download=false&lang=${viewLang}`}
            leftSection={<IconCode size={14} />} disabled={v.errors > 0}>Исходник</Button>
        </Group>
        <Group gap="xs">
          {/* Nothing about a vacancy when none is linked (spec 009 §10). */}
          {v.vacancy && (
            <>
              <Text size="sm" c="dimmed">Вакансия:</Text>
              <Anchor component={Link} to={`/vacancies/${v.vacancy.id}`} size="sm">
                {v.vacancy.company ? `${v.vacancy.company} — ` : ''}{v.vacancy.title}
              </Anchor>
              <Button size="compact-xs" variant="subtle" color="gray" onClick={() => patch.mutate({ vacancy_id: null })}>отвязать</Button>
            </>
          )}
          <Button size="compact-xs" variant="subtle" leftSection={<IconArrowsLeftRight size={12} />} component={Link}
            to={`/cv/compare?left=${v.id}&right=base`}>Сравнить</Button>
          <Tooltip label={tailorReason ?? ''} disabled={!tailorReason}>
            <span>
              <Button size="compact-xs" variant="subtle" leftSection={<IconSparkles size={12} />} component={Link}
                to={`/cv/${v.id}/tailor`} disabled={!!tailorReason}>Подстроить под вакансию</Button>
            </span>
          </Tooltip>
          <Button size="compact-xs" variant="subtle" leftSection={<IconCopy size={12} />} onClick={() => setCopying(true)}>Копировать</Button>
          <Button size="compact-xs" variant="subtle" leftSection={<IconGitBranch size={12} />} onClick={() => setHeir(true)}>Создать наследника</Button>
          <Button size="compact-xs" variant="subtle" color="violet" leftSection={<IconFileTypography size={12} />}
            disabled={v.errors > 0} onClick={() => setTex(true)}>Править как TeX</Button>
          <Button size="compact-xs" variant="subtle" leftSection={<IconCamera size={12} />} component={Link}
            to={`/cv?view=list&kinds=snapshot&base_id=${v.id}`}>Снимки</Button>
          <Tooltip label="Без отклика — например, версия, размещённая на площадке">
            <Button size="compact-xs" variant="subtle" leftSection={<IconCameraPlus size={12} />}
              disabled={v.errors > 0} onClick={() => setTaking(true)}>Сделать снимок</Button>
          </Tooltip>
          <Button size="compact-xs" variant="subtle" component={Link} to="/cv/profile">Профиль</Button>
          <CopyVariantModal source={{ id: v.id, name: v.name }} opened={copying} onClose={() => setCopying(false)} />
          <CopyVariantModal source={{ id: v.id, name: v.name }} child opened={heir} onClose={() => setHeir(false)} />
          <TakeSnapshotModal source={taking ? { kind: 'variant', id: v.id, name: v.name } : null} onClose={() => setTaking(false)} />
          <CreateDocumentModal source={{ origin: 'variant', id: v.id, name: v.name }} opened={tex} onClose={() => setTex(false)}
            vacancy={v.vacancy ? { id: v.vacancy.id, platform: undefined, name: `${v.name} (TeX)` } : undefined} />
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
