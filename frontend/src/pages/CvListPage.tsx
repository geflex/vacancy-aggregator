import {
  Button,
  Card,
  Group,
  Pagination,
  SegmentedControl,
  Stack,
  Text,
} from '@mantine/core'
import {
  IconListTree,
  IconPlus,
  IconTable,
  IconTemplate,
  IconUpload,
  IconUser,
} from '@tabler/icons-react'
import { useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router'
import { useCvLibrary } from '../api/hooks'
import type { CvLibraryQuery } from '../api/types'
import { CopyVariantModal } from '../components/cv/CopyVariantModal'
import { CreateDocumentModal, type DocumentSource } from '../components/cv/CreateDocumentModal'
import { CreateVariantModal } from '../components/cv/CreateVariantModal'
import { PageHeader } from '../components/PageHeader'
import { Filters } from '../components/cv/library/Filters'
import { ExportButton, ImportButton, NewDocumentMenu, UploadFileModal } from '../components/cv/library/Toolbar'
import { ListView, TreeView } from '../components/cv/library/Views'
import { SAVED_QUERY, hasFilters, parseQuery, storage, toSearch } from '../components/cv/library/query'
import type { RowActions } from '../components/cv/library/query'
import { QueryStatus } from '../components/QueryStatus'

/** «Резюме»: the library of variants, snapshots and files (spec 016 §5, §6; 009 §10). */
export function CvListPage() {
  const [searchParams] = useSearchParams()
  // Without parameters — the filters used last time (spec 016 §5.1), before the first render of
  // the list: otherwise it shows and loads the unfiltered one first.
  const saved = searchParams.toString() ? null : storage(() => localStorage.getItem(SAVED_QUERY), null)
  if (saved) return <Navigate to={{ search: saved }} replace />
  return <CvLibrary />
}

function CvLibrary() {
  const [searchParams, setSearchParams] = useSearchParams()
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
          <Button component={Link} to="/cv/external" variant="default" leftSection={<IconTemplate size={16} />}>Внешние резюме</Button>
          <Button leftSection={<IconPlus size={16} />} onClick={() => setCreating(true)}>Создать</Button>
          <Button variant="light" leftSection={<IconUpload size={16} />} onClick={() => setUploading(true)}>Загрузить</Button>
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
        {page.data === undefined ? (
          <QueryStatus query={page} />
        ) : !page.data?.items.length ? (
          <Text c="dimmed" ta="center" py="xl">
            {hasFilters(query) ? 'Ничего не найдено — измените фильтры.' : 'Резюме пока нет. Заполните профиль и создайте первый вариант.'}
          </Text>
        ) : view === 'tree' ? (
          <TreeView items={page.data.items} expandAll={hasFilters(query)} actions={actions} />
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
