import {
  ActionIcon,
  Anchor,
  Badge,
  Button,
  Card,
  Center,
  Checkbox,
  Collapse,
  FileButton,
  FileInput,
  Group,
  HoverCard,
  Loader,
  Menu,
  Modal,
  MultiSelect,
  Pagination,
  Popover,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Tooltip,
  UnstyledButton,
} from '@mantine/core'
import { DateInput } from '@mantine/dates'
import { useDebouncedValue } from '@mantine/hooks'
import { modals } from '@mantine/modals'
import {
  IconAlertTriangle,
  IconCamera,
  IconChevronDown,
  IconChevronRight,
  IconCopy,
  IconDots,
  IconDownload,
  IconFileCv,
  IconFileText,
  IconFileTypography,
  IconFilter,
  IconGitBranch,
  IconListTree,
  IconPlus,
  IconSearch,
  IconSortAscending,
  IconSortDescending,
  IconTable,
  IconTemplate,
  IconTrash,
  IconUpload,
  IconUser,
  IconX,
} from '@tabler/icons-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { api } from '../api/client'
import {
  useCreateCvDocument,
  useCvLibrary,
  useCvVariants,
  useDeleteCvDocument,
  useDeleteCvFile,
  useDeleteCvSnapshot,
  useDeleteCvVariant,
  useImportCv,
  useImportCvArchive,
  useUploadCvDocument,
  useUploadCvFile,
} from '../api/hooks'
import type { CvLibraryItem, CvLibraryKind, CvLibraryQuery } from '../api/types'
import { CopyVariantModal } from '../components/cv/CopyVariantModal'
import { CreateDocumentModal, type DocumentSource } from '../components/cv/CreateDocumentModal'
import { SnapshotCopyModal } from '../components/cv/Divergence'
import { CreateVariantModal } from '../components/cv/CreateVariantModal'
import { PageHeader } from '../components/PageHeader'
import { OUTCOME_COLORS, STAGE_COLORS, useLabels } from '../lib/applications'
import { LANGS, LEVELS, levelLabel } from '../lib/cv'
import { formatDate, plural } from '../lib/format'

const SAVED_QUERY = 'cv-library-query'
const COLLAPSED = 'cv-library-collapsed'
const KINDS: { value: CvLibraryKind; label: string }[] = [
  { value: 'variant', label: 'Варианты' },
  { value: 'document', label: 'TeX-документы' },
  { value: 'snapshot', label: 'Снимки' },
  { value: 'file', label: 'Файлы' },
]
const SORTS = [
  { value: 'updated', label: 'по дате правки' },
  { value: 'applied', label: 'по последнему отклику' },
  { value: 'name', label: 'по названию' },
  { value: 'applications', label: 'по числу откликов' },
]
const LISTS = ['kinds', 'langs', 'levels', 'stages', 'outcomes'] as const
/** Keys that only shape the output, not what matches. */
const PRESENTATION = new Set(['view', 'sort', 'order', 'page'])

function storage<T>(read: () => T, fallback: T): T {
  try {
    return read()
  } catch {
    return fallback
  }
}

function parseQuery(sp: URLSearchParams): CvLibraryQuery {
  const q: CvLibraryQuery = {}
  for (const key of LISTS) {
    const values = sp.getAll(key)
    if (values.length) (q as Record<string, unknown>)[key] = values
  }
  const str = (key: string) => sp.get(key) || undefined
  q.q = str('q')
  q.base_id = sp.get('base_id') ? Number(sp.get('base_id')) : undefined
  q.applied = sp.get('applied') === 'true' ? true : sp.get('applied') === 'false' ? false : undefined
  q.date_field = (str('date_field') as CvLibraryQuery['date_field']) ?? undefined
  q.date_from = str('date_from')
  q.date_to = str('date_to')
  q.errors = sp.get('errors') === 'true' || undefined
  q.extra_skills = sp.get('extra_skills') === 'true' || undefined
  q.build_errors = sp.get('build_errors') === 'true' || undefined
  q.sort = (str('sort') as CvLibraryQuery['sort']) ?? undefined
  q.order = (str('order') as CvLibraryQuery['order']) ?? undefined
  q.view = (str('view') as CvLibraryQuery['view']) ?? undefined
  q.page = sp.get('page') ? Number(sp.get('page')) : undefined
  return q
}

function toSearch(q: CvLibraryQuery): URLSearchParams {
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(q)) {
    if (value === undefined || value === null || value === '' || value === false) continue
    if (Array.isArray(value)) value.forEach((v) => sp.append(key, String(v)))
    else sp.append(key, String(value))
  }
  return sp
}

const hasFilters = (q: CvLibraryQuery) =>
  Object.entries(q).some(([k, v]) => !PRESENTATION.has(k) && v !== undefined && v !== '' && !(Array.isArray(v) && !v.length))

const PATHS: Record<CvLibraryKind, string> = { variant: '/cv', document: '/cv/documents', snapshot: '/cv/snapshots', file: '/cv/files' }
const itemPath = (item: { kind: CvLibraryKind; id: number }) => `${PATHS[item.kind]}/${item.id}`

/** Rows' actions open the «Править как TeX» dialog through this (spec 020 §3.2). */
type RowActions = { onCopy: (v: { id: number; name: string }) => void; onTex: (source: DocumentSource) => void }

/** «Резюме»: the library of variants, snapshots and files (spec 016 §5, §6; 009 §10). */
export function CvListPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  // Without parameters — the filters used last time (spec 016 §5.1).
  useEffect(() => {
    if (searchParams.toString()) return
    const saved = storage(() => localStorage.getItem(SAVED_QUERY), null)
    if (saved) setSearchParams(new URLSearchParams(saved), { replace: true })
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const query = parseQuery(searchParams)
  const setQuery = (patch: Partial<CvLibraryQuery>, keepPage = false) => {
    const next = toSearch({ ...query, ...patch, ...(keepPage ? {} : { page: undefined }) })
    storage(() => localStorage.setItem(SAVED_QUERY, next.toString()), undefined)
    setSearchParams(next, { replace: true })
  }
  const view = query.view ?? 'tree'
  const page = useCvLibrary({ ...query, view })
  const [creating, setCreating] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [copying, setCopying] = useState<{ id: number; name: string } | null>(null)
  const [tex, setTex] = useState<DocumentSource | null>(null)
  const actions: RowActions = { onCopy: setCopying, onTex: setTex }

  return (
    <Stack maw={1200}>
      <PageHeader>Резюме</PageHeader>
      <Group justify="space-between">
        <Group gap="xs">
          <Button component={Link} to="/cv/profile" variant="default" leftSection={<IconUser size={16} />}>Профиль</Button>
          <Button component={Link} to="/cv/templates" variant="default" leftSection={<IconTemplate size={16} />}>Шаблоны</Button>
          <Button leftSection={<IconPlus size={16} />} onClick={() => setCreating(true)}>Новый вариант</Button>
          <Button variant="light" leftSection={<IconUpload size={16} />} onClick={() => setUploading(true)}>Загрузить файл</Button>
          <NewDocumentMenu />
        </Group>
        <Group gap="xs">
          <ExportButton />
          <ImportButton />
        </Group>
      </Group>
      <Filters query={query} setQuery={setQuery} />
      <Card withBorder p={0}>
        <Group justify="space-between" px="md" py="xs" style={{ borderBottom: '1px solid var(--mantine-color-default-border)' }}>
          <Text size="sm" c="dimmed">
            {page.data ? `Найдено: ${page.data.matched}` : ' '}
          </Text>
          <SegmentedControl size="xs" value={view} onChange={(v) => setQuery({ view: v as 'tree' | 'list' })}
            data={[
              { value: 'tree', label: <Group gap={4} wrap="nowrap"><IconListTree size={14} />Дерево</Group> },
              { value: 'list', label: <Group gap={4} wrap="nowrap"><IconTable size={14} />Список</Group> },
            ]} />
        </Group>
        {page.isPending ? (
          <Center py="xl"><Loader /></Center>
        ) : !page.data?.items.length ? (
          <Text c="dimmed" ta="center" py="xl">
            {hasFilters(query) ? 'Ничего не найдено — измените фильтры.' : 'Резюме пока нет. Заполните профиль и создайте первый вариант.'}
          </Text>
        ) : view === 'tree' ? (
          <TreeView items={page.data.items} expandSnapshots={hasFilters(query)} actions={actions} />
        ) : (
          <ListView items={page.data.items} query={query} setQuery={setQuery} actions={actions} />
        )}
      </Card>
      {page.data && page.data.pages > 1 && (
        <Group justify="center">
          <Pagination total={page.data.pages} value={page.data.page} onChange={(p) => setQuery({ page: p }, true)} />
        </Group>
      )}
      <CreateVariantModal opened={creating} onClose={() => setCreating(false)} />
      <UploadFileModal opened={uploading} onClose={() => setUploading(false)} />
      <CopyVariantModal source={copying} opened={copying !== null} onClose={() => setCopying(null)} />
      <CreateDocumentModal opened={tex !== null} source={tex} onClose={() => setTex(null)} />
    </Stack>
  )
}

/** «TeX-документ»: an empty one or an uploaded `.tex` (spec 020 §3.2). */
function NewDocumentMenu() {
  const create = useCreateCvDocument()
  const upload = useUploadCvDocument()
  const navigate = useNavigate()
  const open = (made: { id: number }) => navigate(`/cv/documents/${made.id}`)
  return (
    <Menu position="bottom-start" withinPortal>
      <Menu.Target>
        <Button variant="light" color="violet" leftSection={<IconFileTypography size={16} />} rightSection={<IconChevronDown size={14} />}
          loading={create.isPending || upload.isPending}>TeX-документ</Button>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Item leftSection={<IconPlus size={14} />} onClick={() => create.mutate({ origin: 'empty' }, { onSuccess: open })}>Пустой</Menu.Item>
        <FileButton accept=".tex" onChange={(file) => file && upload.mutate(file, { onSuccess: open })}>
          {(props) => <Menu.Item {...props} leftSection={<IconUpload size={14} />}>Загрузить .tex</Menu.Item>}
        </FileButton>
        <Menu.Label>Из варианта или снимка — «Править как TeX» в его меню</Menu.Label>
      </Menu.Dropdown>
    </Menu>
  )
}

// --- filters -------------------------------------------------------------------------------------

function Filters({ query, setQuery }: { query: CvLibraryQuery; setQuery: (p: Partial<CvLibraryQuery>) => void }) {
  const { catalog } = useLabels()
  const variants = useCvVariants().data ?? []
  const [search, setSearch] = useState(query.q ?? '')
  const [debounced] = useDebouncedValue(search, 300)
  useEffect(() => {
    if ((debounced || undefined) !== query.q) setQuery({ q: debounced || undefined })
  }, [debounced]) // eslint-disable-line react-hooks/exhaustive-deps
  const [more, setMore] = useState(() =>
    Boolean(query.langs || query.levels || query.base_id || query.applied !== undefined || query.stages || query.outcomes || query.date_from || query.date_to || query.errors || query.extra_skills || query.build_errors),
  )
  const order = query.order ?? (query.sort === 'name' ? 'asc' : 'desc')
  const reset = () => {
    setSearch('')
    setQuery({
      q: undefined, kinds: undefined, langs: undefined, levels: undefined, base_id: undefined, applied: undefined,
      stages: undefined, outcomes: undefined, date_field: undefined, date_from: undefined, date_to: undefined,
      errors: undefined, extra_skills: undefined, build_errors: undefined,
    })
  }
  return (
    <Card withBorder p="sm">
      <Stack gap="xs">
        <Group gap="xs" wrap="wrap">
          <TextInput placeholder="Название, компания, вакансия" leftSection={<IconSearch size={14} />} style={{ flex: 1, minWidth: 220 }}
            value={search} onChange={(e) => setSearch(e.currentTarget.value)}
            rightSection={search ? <ActionIcon size="sm" variant="subtle" onClick={() => setSearch('')}><IconX size={12} /></ActionIcon> : null} />
          <MultiSelect placeholder={query.kinds?.length ? undefined : 'Все типы'} data={KINDS} value={query.kinds ?? []} w={260}
            onChange={(v) => setQuery({ kinds: v.length ? (v as CvLibraryKind[]) : undefined })} clearable />
          <Select data={SORTS} value={query.sort ?? 'updated'} w={210} allowDeselect={false}
            onChange={(v) => setQuery({ sort: (v as CvLibraryQuery['sort']) ?? undefined, order: undefined })} />
          <Tooltip label={order === 'asc' ? 'По возрастанию' : 'По убыванию'}>
            <ActionIcon variant="default" size="lg" onClick={() => setQuery({ order: order === 'asc' ? 'desc' : 'asc' })}>
              {order === 'asc' ? <IconSortAscending size={16} /> : <IconSortDescending size={16} />}
            </ActionIcon>
          </Tooltip>
          <Button variant={more ? 'light' : 'default'} leftSection={<IconFilter size={14} />} onClick={() => setMore((m) => !m)}>Фильтры</Button>
          {hasFilters(query) && <Button variant="subtle" color="gray" onClick={reset}>Сбросить</Button>}
        </Group>
        <Collapse expanded={more}>
          <Group gap="xs" align="flex-end" wrap="wrap">
            <MultiSelect label="Язык" data={LANGS} value={query.langs ?? []} w={150} clearable
              onChange={(v) => setQuery({ langs: v.length ? v : undefined })} />
            <MultiSelect label="Уровень" data={LEVELS} value={query.levels ?? []} w={220} clearable
              onChange={(v) => setQuery({ levels: v.length ? v : undefined })} />
            <Select label="Основа" placeholder="любая" searchable clearable w={220} value={query.base_id ? String(query.base_id) : null}
              data={variants.map((v) => ({ value: String(v.id), label: v.name }))}
              onChange={(v) => setQuery({ base_id: v ? Number(v) : undefined })} />
            <Select label="Отклики" w={150} allowDeselect={false}
              value={query.applied === undefined || query.applied === null ? 'any' : String(query.applied)}
              data={[{ value: 'any', label: 'все' }, { value: 'true', label: 'есть' }, { value: 'false', label: 'нет' }]}
              onChange={(v) => setQuery({ applied: v === 'true' ? true : v === 'false' ? false : undefined })} />
            <MultiSelect label="Этап отклика" w={220} clearable value={query.stages ?? []}
              data={(catalog?.stages ?? []).map((s) => ({ value: s.value, label: s.label }))}
              onChange={(v) => setQuery({ stages: v.length ? v : undefined })} />
            <MultiSelect label="Итог" w={200} clearable value={query.outcomes ?? []}
              data={(catalog?.outcomes ?? []).map((s) => ({ value: s.value, label: s.label }))}
              onChange={(v) => setQuery({ outcomes: v.length ? v : undefined })} />
          </Group>
          <Group gap="xs" align="flex-end" mt="xs" wrap="wrap">
            <Select label="Период" w={170} allowDeselect={false} value={query.date_field ?? 'updated'}
              data={[{ value: 'updated', label: 'дата правки' }, { value: 'applied', label: 'дата отклика' }]}
              onChange={(v) => setQuery({ date_field: v === 'applied' ? 'applied' : undefined })} />
            <DateInput placeholder="с" clearable valueFormat="DD.MM.YYYY" w={140} value={query.date_from ?? null}
              onChange={(v) => setQuery({ date_from: (v as string | null) || undefined })} />
            <DateInput placeholder="по" clearable valueFormat="DD.MM.YYYY" w={140} value={query.date_to ?? null}
              onChange={(v) => setQuery({ date_to: (v as string | null) || undefined })} />
            <Checkbox label="есть ошибки" checked={!!query.errors} onChange={(e) => setQuery({ errors: e.currentTarget.checked || undefined })} mb={8} />
            <Checkbox label="навыки без опыта" checked={!!query.extra_skills}
              onChange={(e) => setQuery({ extra_skills: e.currentTarget.checked || undefined })} mb={8} />
            <Checkbox label="не собирается (TeX)" checked={!!query.build_errors}
              onChange={(e) => setQuery({ build_errors: e.currentTarget.checked || undefined })} mb={8} />
          </Group>
        </Collapse>
      </Stack>
    </Card>
  )
}

// --- rows ----------------------------------------------------------------------------------------

function KindIcon({ kind }: { kind: CvLibraryKind }) {
  if (kind === 'variant') return <Tooltip label="Вариант"><IconFileCv size={16} color="var(--mantine-color-blue-6)" /></Tooltip>
  if (kind === 'snapshot') return <Tooltip label="Снимок — не меняется"><IconCamera size={16} color="var(--mantine-color-teal-6)" /></Tooltip>
  if (kind === 'document') return <Tooltip label="TeX-документ — свёрстан вручную"><IconFileTypography size={16} color="var(--mantine-color-violet-6)" /></Tooltip>
  return <Tooltip label="Файл"><IconFileText size={16} color="var(--mantine-color-gray-6)" /></Tooltip>
}

/** «N · дальше: M · оффер: K» with the applications on hover (spec 016 §5.3). */
function Applications({ item, compact = false }: { item: CvLibraryItem; compact?: boolean }) {
  const labels = useLabels()
  if (!item.applications_count) return null
  const parts = [compact ? String(item.applications_count) : `откликов: ${item.applications_count}`]
  if (item.advanced_count) parts.push(`дальше: ${item.advanced_count}`)
  if (item.offer_count) parts.push(`оффер: ${item.offer_count}`)
  return (
    <HoverCard width={380} shadow="md" openDelay={200} withinPortal>
      <HoverCard.Target>
        {compact ? (
          <Text size="sm" c={item.offer_count ? 'green' : item.advanced_count ? 'violet' : undefined} style={{ whiteSpace: 'nowrap', cursor: 'default' }}>
            {parts.join(' · ')}
          </Text>
        ) : (
          <Badge size="sm" variant="light" color={item.offer_count ? 'green' : item.advanced_count ? 'violet' : 'gray'} style={{ cursor: 'default', flexShrink: 0 }}>
            {parts.join(' · ')}
          </Badge>
        )}
      </HoverCard.Target>
      <HoverCard.Dropdown>
        <Stack gap={6}>
          {item.applications.map((a) => (
            <Group key={`${a.vacancy_id}-${a.applied_at}`} gap={6} wrap="nowrap" justify="space-between">
              <Anchor component={Link} to={`/vacancies/${a.vacancy_id}`} size="sm" truncate style={{ minWidth: 0 }}>
                {a.company ? `${a.company} — ` : ''}{a.title}
              </Anchor>
              <Group gap={4} wrap="nowrap">
                <Badge size="xs" color={STAGE_COLORS[a.stage] ?? 'gray'}>{labels.stage(a.stage)}</Badge>
                {a.outcome && <Badge size="xs" variant="outline" color={OUTCOME_COLORS[a.outcome] ?? 'gray'}>{labels.outcome(a.outcome)}</Badge>}
                <Text size="xs" c="dimmed">{formatDate(a.applied_at)}</Text>
              </Group>
            </Group>
          ))}
          {item.applications_count > item.applications.length && (
            <Text size="xs" c="dimmed">и ещё {item.applications_count - item.applications.length}</Text>
          )}
        </Stack>
      </HoverCard.Dropdown>
    </HoverCard>
  )
}

function Badges({ item }: { item: CvLibraryItem }) {
  return (
    <>
      {item.lang && <Badge size="sm" variant="light">{item.lang.toUpperCase()}</Badge>}
      {item.level && <Badge size="sm" variant="light" color="grape">{levelLabel(item.level)}</Badge>}
      {item.errors > 0 && <Badge size="sm" color="red">ошибок: {item.errors}</Badge>}
      {item.build_failed && <Badge size="sm" color="red">не собирается</Badge>}
      {item.has_extra_skills && (
        <Tooltip label="В «Навыках» есть навыки без опыта">
          <Badge size="sm" color="yellow" leftSection={<IconAlertTriangle size={12} />}>без опыта</Badge>
        </Tooltip>
      )}
    </>
  )
}

function Actions({ item, actions }: { item: CvLibraryItem; actions: RowActions }) {
  const { onCopy, onTex } = actions
  const [snapshotCopy, setSnapshotCopy] = useState<'copy' | 'child' | null>(null)
  const variants = useCvVariants().data ?? []
  const removeVariant = useDeleteCvVariant()
  const removeSnapshot = useDeleteCvSnapshot()
  const removeFile = useDeleteCvFile()
  const removeDocument = useDeleteCvDocument()
  const copyDocument = useCreateCvDocument()
  const navigate = useNavigate()
  // A snapshot of a TeX document has no profile base: no copy or child (spec 020 §6).
  const ofDocument = item.kind === 'snapshot' && !!item.parent_key?.startsWith('d:')
  const used = item.applications_count
    ? `Используется в ${item.applications_count} ${plural(item.applications_count, 'отклике', 'откликах', 'откликах')} — файлы в откликах останутся.`
    : 'Откликов с ним нет.'
  const confirmDelete = () => {
    if (item.kind === 'variant') {
      const children = variants.filter((v) => v.parent_id === item.id).length
      modals.openConfirmModal({
        title: `Удалить вариант «${item.name}»?`,
        children: (
          <Text size="sm">
            {children > 0
              ? `У него ${children} наследник(ов): унаследованное от него станет их собственным, резюме наследников не изменятся.`
              : 'Снимки этого варианта останутся в библиотеке.'}
          </Text>
        ),
        labels: { confirm: 'Удалить', cancel: 'Отмена' },
        confirmProps: { color: 'red' },
        onConfirm: () => removeVariant.mutate(item.id),
      })
      return
    }
    if (item.kind === 'document') {
      modals.openConfirmModal({
        title: `Удалить TeX-документ «${item.name}»?`,
        children: <Text size="sm">{item.snapshots_count ? 'Его снимки и отклики останутся.' : 'Откликов с ним нет.'}</Text>,
        labels: { confirm: 'Удалить', cancel: 'Отмена' },
        confirmProps: { color: 'red' },
        onConfirm: () => removeDocument.mutate(item.id),
      })
      return
    }
    modals.openConfirmModal({
      title: `Удалить ${item.kind === 'snapshot' ? 'снимок' : 'файл'} «${item.name}» из библиотеки?`,
      children: <Text size="sm">{used}</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => (item.kind === 'snapshot' ? removeSnapshot : removeFile).mutate(item.id),
    })
  }
  const download = {
    variant: `/api/cv/variants/${item.id}/pdf`,
    document: `/api/cv/documents/${item.id}/pdf`,
    snapshot: `/api/cv/snapshots/${item.id}/pdf`,
    file: `/api/cv/files/${item.id}/download`,
  }[item.kind]
  return (
    <Menu position="bottom-end" withinPortal>
      <Menu.Target>
        <ActionIcon size="sm" variant="subtle" color="gray"><IconDots size={14} /></ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        {item.kind === 'variant' && (
          <Menu.Item leftSection={<IconCopy size={14} />} onClick={() => onCopy({ id: item.id, name: item.name })}>Копировать</Menu.Item>
        )}
        {item.kind === 'snapshot' && !ofDocument && (
          <>
            <Menu.Item leftSection={<IconCopy size={14} />} onClick={() => setSnapshotCopy('copy')}>Копировать</Menu.Item>
            <Menu.Item leftSection={<IconGitBranch size={14} />} onClick={() => setSnapshotCopy('child')}>Создать наследника</Menu.Item>
          </>
        )}
        {item.kind === 'document' && (
          <Menu.Item leftSection={<IconCopy size={14} />}
            onClick={() => copyDocument.mutate({ origin: 'document', source_id: item.id }, { onSuccess: (made) => navigate(`/cv/documents/${made.id}`) })}>
            Копировать
          </Menu.Item>
        )}
        {(item.kind === 'variant' || item.kind === 'snapshot') && (
          <Menu.Item leftSection={<IconFileTypography size={14} />} disabled={item.kind === 'variant' && item.errors > 0}
            onClick={() => onTex({ origin: item.kind as 'variant' | 'snapshot', id: item.id, name: item.name })}>
            Править как TeX
          </Menu.Item>
        )}
        <Menu.Item leftSection={<IconDownload size={14} />} component="a" href={download}
          disabled={(item.kind === 'variant' && item.errors > 0) || item.build_failed}>
          Скачать {item.kind === 'file' ? 'файл' : 'PDF'}
        </Menu.Item>
        <Menu.Item leftSection={<IconTrash size={14} />} color="red" onClick={confirmDelete}>Удалить</Menu.Item>
      </Menu.Dropdown>
      <SnapshotCopyModal snapshot={snapshotCopy ? { id: item.id, name: item.name } : null} child={snapshotCopy === 'child'}
        onClose={() => setSnapshotCopy(null)} />
    </Menu>
  )
}

function Row({ item, depth, lead, actions }: { item: CvLibraryItem; depth: number; lead?: ReactNode; actions: RowActions }) {
  return (
    <Group justify="space-between" py={6} pr="md" pl={12 + depth * 24} wrap="nowrap"
      style={{ borderBottom: '1px solid var(--mantine-color-default-border)', opacity: item.matched ? 1 : 0.45 }}>
      <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
        <div style={{ width: 18, display: 'flex' }}>{lead}</div>
        <KindIcon kind={item.kind} />
        <Text component={Link} to={itemPath(item)} fw={item.kind === 'variant' ? 500 : 400} truncate>{item.name}</Text>
        <Badges item={item} />
        {item.vacancy && (
          <Text component={Link} to={`/vacancies/${item.vacancy.id}`} size="sm" c="dimmed" truncate>
            → {item.vacancy.company ? `${item.vacancy.company} — ` : ''}{item.vacancy.title}
          </Text>
        )}
        {item.kind === 'file' && item.file && <Text size="xs" c="dimmed" truncate>{item.file.name}</Text>}
      </Group>
      <Group gap="xs" wrap="nowrap">
        <Applications item={item} />
        <Tooltip label={editable(item) ? 'Правка' : 'Создан'}>
          <Text size="xs" c="dimmed" ta="right" style={{ whiteSpace: 'nowrap' }}>{formatDate(editable(item) ? item.updated_at : item.created_at)}</Text>
        </Tooltip>
        <Actions item={item} actions={actions} />
      </Group>
    </Group>
  )
}

const editable = (item: CvLibraryItem) => item.kind === 'variant' || item.kind === 'document'

// --- tree (spec 016 §6.1) ------------------------------------------------------------------------

function TreeView({ items, expandSnapshots, actions }: { items: CvLibraryItem[]; expandSnapshots: boolean; actions: RowActions }) {
  const [collapsed, setCollapsed] = useState<Set<string>>(
    () => new Set(storage(() => JSON.parse(localStorage.getItem(COLLAPSED) ?? '[]') as string[], [])),
  )
  const [openSnapshots, setOpenSnapshots] = useState<Set<string>>(new Set())
  const toggle = (key: string) => {
    const next = new Set(collapsed)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    setCollapsed(next)
    storage(() => localStorage.setItem(COLLAPSED, JSON.stringify([...next])), undefined)
  }
  const children = new Map<string | null, CvLibraryItem[]>()
  for (const item of items) children.set(item.parent_key, [...(children.get(item.parent_key) ?? []), item])

  const node = (item: CvLibraryItem, depth: number): ReactNode => {
    const kids = children.get(item.key) ?? []
    const variants = kids.filter((k) => k.kind === 'variant')
    const snapshots = kids.filter((k) => k.kind === 'snapshot')
    const documents = kids.filter((k) => k.kind === 'document')
    const isCollapsed = collapsed.has(item.key)
    const isOpen = (key: string) => (expandSnapshots ? !openSnapshots.has(key) : openSnapshots.has(key))
    const toggleOpen = (key: string) => {
      const next = new Set(openSnapshots)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      setOpenSnapshots(next)
    }
    // A folded group of children: «снимки: N», «TeX: N» (spec 016 §6.1, 020 §4.2).
    const group = (key: string, icon: ReactNode, label: string, list: CvLibraryItem[]) =>
      list.length > 0 && (
        <>
          <UnstyledButton onClick={() => toggleOpen(key)} w="100%"
            style={{ borderBottom: '1px solid var(--mantine-color-default-border)', padding: `4px 12px 4px ${12 + (depth + 1) * 24}px` }}>
            <Group gap={6}>
              {isOpen(key) ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
              {icon}
              <Text size="sm" c="dimmed">{label}: {list.length}</Text>
            </Group>
          </UnstyledButton>
          {isOpen(key) && list.map((k) => node(k, depth + 2))}
        </>
      )
    const lead = kids.length ? (
      <UnstyledButton onClick={() => toggle(item.key)} aria-label={isCollapsed ? 'Развернуть' : 'Свернуть'}>
        {isCollapsed ? <IconChevronRight size={16} /> : <IconChevronDown size={16} />}
      </UnstyledButton>
    ) : null
    return (
      <div key={item.key}>
        <Row item={item} depth={depth} lead={lead} actions={actions} />
        {!isCollapsed && (
          <>
            {variants.map((k) => node(k, depth + 1))}
            {group(`tex:${item.key}`, <IconFileTypography size={14} color="var(--mantine-color-violet-6)" />, 'TeX', documents)}
            {group(item.key, <IconCamera size={14} color="var(--mantine-color-teal-6)" />, 'снимки', snapshots)}
          </>
        )}
      </div>
    )
  }
  const roots = children.get(null) ?? []
  const section = (title: string, list: CvLibraryItem[]) =>
    list.length > 0 && (
      <>
        <Text size="xs" fw={600} c="dimmed" tt="uppercase" px="md" pt="sm" pb={4} style={{ borderBottom: '1px solid var(--mantine-color-default-border)' }}>
          {title}
        </Text>
        {list.map((item) => node(item, 0))}
      </>
    )
  return (
    <div>
      {roots.filter((r) => r.kind === 'variant').map((item) => node(item, 0))}
      {section('TeX-документы', roots.filter((r) => r.kind === 'document'))}
      {section('Снимки без варианта', roots.filter((r) => r.kind === 'snapshot'))}
      {section('Файлы', roots.filter((r) => r.kind === 'file'))}
    </div>
  )
}

// --- list (spec 016 §6.2) ------------------------------------------------------------------------

function ListView({ items, query, setQuery, actions }: {
  items: CvLibraryItem[]
  query: CvLibraryQuery
  setQuery: (p: Partial<CvLibraryQuery>) => void
  actions: RowActions
}) {
  const sort = query.sort ?? 'updated'
  const order = query.order ?? (sort === 'name' ? 'asc' : 'desc')
  const header = (label: string, key?: CvLibraryQuery['sort']) =>
    key ? (
      <UnstyledButton onClick={() => setQuery(sort === key ? { order: order === 'asc' ? 'desc' : 'asc' } : { sort: key, order: undefined })}>
        <Group gap={2} wrap="nowrap">
          <Text size="sm" fw={600}>{label}</Text>
          {sort === key && (order === 'asc' ? <IconSortAscending size={14} /> : <IconSortDescending size={14} />)}
        </Group>
      </UnstyledButton>
    ) : (
      <Text size="sm" fw={600}>{label}</Text>
    )
  return (
    <Table.ScrollContainer minWidth={900}>
      <Table highlightOnHover verticalSpacing={6}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>{header('Название', 'name')}</Table.Th>
            <Table.Th>{header('Язык')}</Table.Th>
            <Table.Th>{header('Уровень')}</Table.Th>
            <Table.Th>{header('Основа')}</Table.Th>
            <Table.Th>{header('Отклики', 'applications')}</Table.Th>
            <Table.Th>{header('Последний отклик', 'applied')}</Table.Th>
            <Table.Th>{header('Правка', 'updated')}</Table.Th>
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {items.map((item) => (
            <Table.Tr key={item.key}>
              <Table.Td maw={380}>
                <Group gap="xs" wrap="nowrap">
                  <KindIcon kind={item.kind} />
                  <Text component={Link} to={itemPath(item)} size="sm" fw={item.kind === 'variant' ? 500 : 400} truncate>{item.name}</Text>
                  {item.errors > 0 && <Badge size="xs" color="red">ошибок: {item.errors}</Badge>}
                  {item.build_failed && <Badge size="xs" color="red">не собирается</Badge>}
                  {item.has_extra_skills && <Badge size="xs" color="yellow">без опыта</Badge>}
                </Group>
                {item.vacancy && (
                  <Text component={Link} to={`/vacancies/${item.vacancy.id}`} size="xs" c="dimmed" truncate display="block">
                    → {item.vacancy.company ? `${item.vacancy.company} — ` : ''}{item.vacancy.title}
                  </Text>
                )}
              </Table.Td>
              <Table.Td>{item.lang ? item.lang.toUpperCase() : '—'}</Table.Td>
              <Table.Td>{item.level ? levelLabel(item.level) : '—'}</Table.Td>
              <Table.Td><Text size="sm" c="dimmed" truncate maw={180}>{item.base ?? '—'}</Text></Table.Td>
              <Table.Td><Applications item={item} compact /></Table.Td>
              <Table.Td><Text size="sm" c="dimmed" style={{ whiteSpace: 'nowrap' }}>{item.last_applied_at ? formatDate(item.last_applied_at) : '—'}</Text></Table.Td>
              <Table.Td><Text size="sm" c="dimmed" style={{ whiteSpace: 'nowrap' }}>{formatDate(item.updated_at)}</Text></Table.Td>
              <Table.Td><Actions item={item} actions={actions} /></Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  )
}

// --- upload, export, import ----------------------------------------------------------------------

function UploadFileModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const upload = useUploadCvFile()
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [lang, setLang] = useState<string | null>(null)
  const [level, setLevel] = useState<string | null>(null)
  const close = () => {
    setFile(null)
    setName('')
    setLang(null)
    setLevel(null)
    onClose()
  }
  const submit = () => {
    if (!file) return
    const body = new FormData()
    body.append('file', file)
    if (name.trim()) body.append('name', name.trim())
    if (lang) body.append('lang', lang)
    if (level) body.append('level', level)
    upload.mutate(body, { onSuccess: close })
  }
  return (
    <Modal opened={opened} onClose={close} title="Загрузить файл резюме">
      <Stack gap="sm">
        <FileInput label="Файл" required placeholder="PDF, DOC, DOCX, ODT, RTF, TXT, MD — до 10 МБ" clearable
          accept=".pdf,.doc,.docx,.odt,.rtf,.txt,.md" leftSection={<IconFileText size={16} />} value={file} onChange={setFile} />
        <TextInput label="Название" placeholder={file ? file.name.replace(/\.[^.]+$/, '') : 'по имени файла'} value={name}
          onChange={(e) => setName(e.currentTarget.value)} />
        <Group grow>
          <Select label="Язык" placeholder="не указан" clearable data={LANGS} value={lang} onChange={setLang} />
          <Select label="Уровень" placeholder="не указан" clearable data={LEVELS} value={level} onChange={setLevel} />
        </Group>
        {upload.error && <Text size="sm" c="red">{upload.error.message}</Text>}
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <Button loading={upload.isPending} disabled={!file} onClick={submit}>Загрузить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}

/** JSON as before, or with the checkbox a zip with snapshots and files (spec 016 §10). */
function ExportButton() {
  const [withFiles, setWithFiles] = useState(false)
  const exportJson = async () => {
    const data = await api<unknown>('/cv/export')
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `cv-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(url)
  }
  const run = () => {
    if (!withFiles) return void exportJson()
    const a = document.createElement('a')
    a.href = '/api/cv/export?files=true'
    a.click()
  }
  return (
    <Popover position="bottom-end" withArrow shadow="md">
      <Popover.Target>
        <Button variant="subtle" leftSection={<IconDownload size={16} />}>Экспорт</Button>
      </Popover.Target>
      <Popover.Dropdown>
        <Stack gap="xs">
          <Checkbox label="со снимками и файлами (zip)" checked={withFiles} onChange={(e) => setWithFiles(e.currentTarget.checked)} />
          <Text size="xs" c="dimmed" maw={260}>
            {withFiles ? 'Профиль, варианты, шаблоны, снимки и файлы библиотеки вместе с самими файлами.' : 'Профиль, варианты и шаблоны (JSON).'}
          </Text>
          <Button size="xs" onClick={run} leftSection={<IconDownload size={14} />}>Скачать</Button>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  )
}

function ImportButton() {
  const importCv = useImportCv()
  const importArchive = useImportCvArchive()
  const importFile = (file: File | null) => {
    if (!file) return
    const zip = file.name.toLowerCase().endsWith('.zip')
    modals.openConfirmModal({
      title: 'Импортировать резюме?',
      children: (
        <Text size="sm">
          Профиль, все варианты и свои шаблоны будут заменены содержимым файла «{file.name}».
          {zip ? ' Снимки и файлы из архива добавятся к библиотеке (уже имеющиеся — пропускаются).' : ''} Снимки в откликах останутся.
        </Text>
      ),
      labels: { confirm: 'Заменить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: async () => (zip ? importArchive.mutate(file) : importCv.mutate(JSON.parse(await file.text()))),
    })
  }
  return (
    <FileButton onChange={importFile} accept="application/json,application/zip,.zip">
      {(props) => <Button variant="subtle" leftSection={<IconUpload size={16} />} loading={importArchive.isPending} {...props}>Импорт</Button>}
    </FileButton>
  )
}
