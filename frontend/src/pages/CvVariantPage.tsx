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
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import {
  IconCamera,
  IconCameraPlus,
  IconCode,
  IconCopy,
  IconDownload,
  IconExternalLink,
  IconFileTypography,
  IconHistory,
  IconLinkOff,
} from '@tabler/icons-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  useCvProfile,
  useCvVariant,
  useCvVariants,
  usePatchCvVariant,
  useSetCvOverrides,
  useVariantDivergence,
} from '../api/hooks'
import type { CvVariantDetail } from '../api/types'
import { CvPreview } from '../components/cv/Preview'
import { CopyVariantModal } from '../components/cv/CopyVariantModal'
import { CreateDocumentModal } from '../components/cv/CreateDocumentModal'
import { RebaseModal } from '../components/cv/Divergence'
import { TakeSnapshotModal } from '../components/cv/TakeSnapshotModal'
import { PageHeader } from '../components/PageHeader'
import { SplitView } from '../components/SplitView'
import { LANGS, LEVELS, getPath, merge, setPath } from '../lib/cv'
import { formatDate } from '../lib/format'
import { ExperienceSection } from '../components/cv/variant/ExperienceSection'
import { HeadSection, LayoutSection, OtherSection } from '../components/cv/variant/OtherSections'
import { SkillsSection } from '../components/cv/variant/SkillsSection'
import { VacancySkills } from '../components/cv/variant/VacancySkills'
import { Reset, Section } from '../components/cv/variant/common'
import type { Ctx } from '../components/cv/variant/context'
import { QueryStatus } from '../components/QueryStatus'

/** A variant: its choices over the profile, with the preview (spec 009 §4, §10). */
export function CvVariantPage() {
  const id = Number(useParams().id)
  const variant = useCvVariant(id)
  const profile = useCvProfile()
  const change = useSetCvOverrides(id)
  if (variant.data === undefined) return <QueryStatus query={variant} />
  if (profile.data === undefined) return <QueryStatus query={profile} />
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
          <Tooltip label="Без отклика — например, версия, размещённая на площадке">
            <Button size="compact-xs" variant="subtle" leftSection={<IconCameraPlus size={12} />}
              disabled={v.errors > 0} onClick={() => setTaking(true)}>Сделать снимок</Button>
          </Tooltip>
          <Button size="compact-xs" variant="subtle" onClick={() => navigate('/cv')}>Все резюме</Button>
          <CopyVariantModal source={{ id: v.id, name: v.name }} opened={copying} onClose={() => setCopying(false)} />
          <TakeSnapshotModal source={taking ? { kind: 'variant', id: v.id, name: v.name } : null} onClose={() => setTaking(false)} />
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
