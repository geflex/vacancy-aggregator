import {
  Anchor,
  Badge,
  Box,
  Button,
  Card,
  Drawer,
  Group,
  Modal,
  NavLink,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconExternalLink, IconPlayerPlay, IconPlus } from '@tabler/icons-react'
import { useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'

import { keys, useRunFailure, useRunSources, useRuns, useRunVacancies, useSaveSettings, useSettings, useSources } from '../api/hooks'
import type { EnqueueResult, RunOut, RunVacancyOut, RunVacanciesOut, SettingsDocument, SourceDocument, SourceOut } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { QueryErrorAlert, QueryStatus } from '../components/QueryStatus'
import { SaveButtons, SaveErrors, SourceForm, Sticky } from '../components/SettingsForm'
import { ManualSourceEditor } from '../components/ManualSourceEditor'
import { SourceGroups } from '../components/SourceGroups'
import { SplitView } from '../components/SplitView'
import { PLATFORM_LABELS, RUN_STATUS, formatDate, formatDuration, fromNow } from '../lib/format'
import { useLeaveGuard } from '../lib/unsaved'
import { SubmitButton } from '../components/SubmitButton'

function StatusBadge({ run, running }: { run: RunOut | null; running?: boolean }) {
  if (running) return <Badge color="blue" variant="light">выполняется</Badge>
  if (!run) return <Badge color="gray" variant="outline">не запускался</Badge>
  const info = RUN_STATUS[run.status]
  return (
    <Tooltip label={run.error} disabled={!run.error} multiline maw={400}>
      <Badge color={info.color} variant="light">{info.label}</Badge>
    </Tooltip>
  )
}

function counters(r: RunOut) {
  return `получено ${r.fetched} · подошло ${r.matched} · новых ${r.created} · обновлено ${r.updated}` +
    (r.skipped ? ` · исключено ${r.skipped}` : '') +
    // Spec 030 §7, §8: new ones not in an allowed language.
    (r.hidden_language ? ` · скрыто по языку ${r.hidden_language}` : '') +
    (r.deleted_language ? ` · удалено по языку ${r.deleted_language}` : '')
}

const TRIGGERS: Record<string, string> = {
  schedule: 'по расписанию',
  add_by_link: 'добавление по ссылке',
  manual: 'вручную',
  cli: 'CLI',
  refresh: 'обновление вакансии',
  recovery: 'добор после прерывания', // spec 040 §5.2
}

function useReport() {
  return (r: EnqueueResult) =>
    notifications.show({
      message: r.queued.length
        ? `Запущено: ${r.queued.join(', ')}${r.busy.length ? `. Уже выполняются: ${r.busy.join(', ')}` : ''}`
        : 'Уже выполняется',
    })
}

const LISTS = [
  { key: 'new', title: 'Новые' },
  { key: 'updated', title: 'Обновлённые' },
  { key: 'returned', title: 'Вернувшиеся' },
] as const

function VacancyList({ title, items }: { title: string; items: RunVacancyOut[] }) {
  if (!items.length) return null
  return (
    <Stack gap={4}>
      <Title order={6}>{title} — {items.length}</Title>
      {items.map((v) => (
        <Box key={`${title}-${v.vacancy_id ?? v.position}`} py={4} style={{ borderBottom: '1px solid var(--mantine-color-default-border)' }}>
          <Group gap="xs" wrap="nowrap" align="flex-start">
            <Box style={{ flex: 1, minWidth: 0 }}>
              {v.url ? (
                <Anchor href={v.url} target="_blank" rel="noreferrer" size="sm" style={{ overflowWrap: 'anywhere' }}>
                  {v.title}
                </Anchor>
              ) : (
                <Text size="sm">{v.title}</Text>
              )}
              {(v.company || v.salary) && (
                <Text size="xs" c="dimmed">{[v.company, v.salary].filter(Boolean).join(' — ')}</Text>
              )}
            </Box>
            {v.auto_linked && <Badge size="sm" variant="light" color="yellow">🔗 автослинк</Badge>}
            {v.deleted && <Badge size="sm" variant="light" color="gray">удалена из базы</Badge>}
          </Group>
        </Box>
      ))}
    </Stack>
  )
}

function RunFailure({ run }: { run: RunOut }) {
  const query = useRunFailure(run.id)
  const failure = query.data
  return (
    <Stack gap="xs" mb="lg" style={{ overflowWrap: 'anywhere' }}>
      <Title order={5}>Контекст ошибки</Title>
      <Text size="sm">Запуск — {TRIGGERS[run.trigger] ?? run.trigger} ({run.trigger})</Text>
      {run.error && <Text size="sm" c="red">{run.error}</Text>}
      {!failure ? <QueryStatus query={query} size="xs" /> : !failure.files.length ? (
        <Text size="sm" c="dimmed">Контекст не сохранён</Text>
      ) : (
        <>
          {failure.url && <Text size="sm">URL — {failure.url}</Text>}
          <Group gap="md">
            {failure.files.map((name) => (
              <Anchor key={name} size="sm" href={`/api/runs/${run.id}/failure/${name}`}
                target={name === 'screenshot.png' ? '_blank' : undefined} rel="noreferrer">
                {name === 'screenshot.png' ? 'Открыть скриншот' : `Скачать ${name}`}
              </Anchor>
            ))}
          </Group>
        </>
      )}
    </Stack>
  )
}

/** The full lists of one run (spec 039 §7.2); old runs have none saved. */
function RunListsDrawer({ run, onClose }: { run: RunOut | null; onClose: () => void }) {
  const lists = useRunVacancies(run?.id ?? 0, !!run)
  const data: RunVacanciesOut | undefined = lists.data
  const empty = data && LISTS.every((s) => data[s.key].length === 0)
  const sections = LISTS.map((s) => ({ title: s.title, items: data?.[s.key] ?? [] }))
  return (
    <Drawer opened={!!run} onClose={onClose} position="right" size="xl"
      title={run ? `Прогон ${formatDate(run.started_at ?? run.requested_at)} — ${run.source_id}` : ''}>
      {run && (run.status === 'failed' || run.status === 'partial') && <RunFailure run={run} />}
      {!run ? null : lists.data === undefined ? <QueryStatus query={lists} /> : data && empty ? (
        <Text size="sm" c="dimmed">Списки не сохранены</Text>
      ) : (
        <Stack gap="md">
          {sections.map((s) => <VacancyList key={s.title} title={s.title} items={s.items} />)}
        </Stack>
      )}
    </Drawer>
  )
}

/** Runs with fixed column widths: a long error wraps instead of squeezing the date, source and status. */
function RunsTable({ runs, showSource = true }: { runs: RunOut[]; showSource?: boolean }) {
  const [selected, setSelected] = useState<RunOut | null>(null)
  return (
    <>
      <Table.ScrollContainer minWidth={720}>
        <Table verticalSpacing={6} layout="fixed">
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={160}>Время</Table.Th>
              <Table.Th w={110}>Длительность</Table.Th>
              {showSource && <Table.Th w={180}>Источник</Table.Th>}
              <Table.Th w={150}>Запуск</Table.Th>
              <Table.Th w={130}>Статус</Table.Th>
              <Table.Th>Результат</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {runs.map((r) => (
              <Table.Tr key={r.id} onClick={() => setSelected(r)} style={{ cursor: 'pointer' }}>
                <Table.Td><Text size="sm">{formatDate(r.started_at ?? r.requested_at)}</Text></Table.Td>
                <Table.Td><Text size="sm">{formatDuration(r.started_at, r.finished_at)}</Text></Table.Td>
                {showSource && (
                  <Table.Td>
                    <Anchor component={Link} to={`/sources/${r.source_id}`} size="sm" display="block" truncate
                      onClick={(e) => e.stopPropagation()}>{r.source_id}</Anchor>
                  </Table.Td>
                )}
                <Table.Td><Text size="sm">{TRIGGERS[r.trigger] ?? r.trigger}</Text></Table.Td>
                <Table.Td><StatusBadge run={r} /></Table.Td>
                <Table.Td>
                  <Text size="xs">{counters(r)}</Text>
                  {r.error && <Text size="xs" c="red" style={{ overflowWrap: 'anywhere' }}>{r.error}</Text>}
                </Table.Td>
              </Table.Tr>
            ))}
            {!runs.length && (
              <Table.Tr><Table.Td colSpan={showSource ? 6 : 5}><Text size="sm" c="dimmed" ta="center" py="md">Прогонов нет</Text></Table.Td></Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <RunListsDrawer run={selected} onClose={() => setSelected(null)} />
    </>
  )
}

function RunsTab({ sources }: { sources: SourceOut[] }) {
  const [params, setParams] = useSearchParams()
  const sourceId = params.get('source_id')
  const runs = useRuns(sourceId ?? undefined, sources.some((s) => s.running))
  return (
    <Stack>
      <Group justify="flex-end">
        <Select placeholder="Все источники" clearable searchable w={260} value={sourceId}
          onChange={(v) => setParams(v ? { source_id: v } : {})}
          data={sources.map((s) => ({ value: s.id, label: s.name }))} />
      </Group>
      <Card withBorder p={0}>
        {runs.data ? <RunsTable runs={runs.data} /> : <Box p="sm"><QueryStatus query={runs} py="md" /></Box>}
      </Card>
    </Stack>
  )
}

/** A new source goes straight into settings.yaml; its card opens for the rest of the settings. */
function AddSource({ settings }: { settings: ReturnType<typeof useSettings> }) {
  const [opened, { open, close }] = useDisclosure()
  const [platform, setPlatform] = useState<string | null>('telegram')
  const [id, setId] = useState('')
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const save = useSaveSettings()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const tg = platform === 'telegram'
  const submit = () => {
    const data = settings.data
    if (!data || !platform) return
    const source: SourceDocument = { id, platform, ...(name.trim() && { name: name.trim() }), ...(tg && { url }) }
    const document = { ...data.document, sources: [...(data.document.sources ?? []), source] } as SettingsDocument
    save.mutate({ document, version: data.version }, {
      onSuccess: async () => {
        // The page drops an unknown source id, so wait for the list to include the new one.
        await qc.refetchQueries({ queryKey: keys.sources })
        close()
        setId('')
        setName('')
        setUrl('')
        navigate(`/sources/${id}`)
      },
    })
  }
  return (
    <>
      <Button variant="light" leftSection={<IconPlus size={16} />} onClick={open} disabled={!settings.data}>Добавить источник</Button>
      <Modal opened={opened} onClose={close} title="Новый источник">
        <Stack>
          <Select label="Платформа" value={platform} onChange={setPlatform} allowDeselect={false}
            data={Object.entries(PLATFORM_LABELS).filter(([v]) => v !== 'manual' && v !== 'telegraph').map(([value, label]) => ({ value, label }))} />
          <TextInput label="ID" description="латиница, цифры, - и _" placeholder={tg ? 'tg-python-jobs' : `${platform}-2`}
            value={id} onChange={(e) => setId(e.currentTarget.value.trim())} data-autofocus />
          <TextInput label="Название" description="в сайдбаре и списке; по умолчанию — id" placeholder="Python Jobs"
            value={name} onChange={(e) => setName(e.currentTarget.value)} />
          {tg && (
            <TextInput label="Канал / топик" description="@channel, @forum/1 или ссылка t.me" placeholder="@job_python"
              value={url} onChange={(e) => setUrl(e.currentTarget.value.trim())} />
          )}
          <SaveErrors error={save.error} />
          <Group justify="flex-end">
            <SubmitButton onClick={submit} loading={save.isPending} disabled={!id || (tg && !url)}>Добавить</SubmitButton>
          </Group>
        </Stack>
      </Modal>
    </>
  )
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <Text size="xs" c="dimmed">{label}</Text>
      <Text size="sm" component="div">{children}</Text>
    </div>
  )
}

function SourceDetail({ source, settings }: { source: SourceOut; settings: ReturnType<typeof useSettings> }) {
  const run = useRunSources()
  const report = useReport()
  const save = useSaveSettings()
  const navigate = useNavigate()
  const runs = useRuns(source.id, source.running, 10)
  const configured: SourceDocument[] = settings.data?.document.sources ?? []
  const index = configured.findIndex((s) => s.id === source.id)
  const original = index >= 0 ? configured[index] : null
  const [draft, setDraft] = useState<SourceDocument | null>(original)
  const dirty = !!draft && JSON.stringify(draft) !== JSON.stringify(original)
  useLeaveGuard(dirty, { text: 'Несохранённые настройки источника пропадут.' })
  const last = source.last_run

  const saveSources = (sources: SourceDocument[], onSuccess: () => void) =>
    save.mutate({ document: { ...settings.data!.document, sources } as SettingsDocument, version: settings.data!.version }, { onSuccess })
  const onSave = () =>
    saveSources(configured.map((s, i) => (i === index ? draft! : s)), () => {
      notifications.show({ message: 'Настройки источника сохранены в settings.yaml' })
      if (draft!.id !== source.id) navigate(`/sources/${draft!.id}`, { replace: true })
    })
  const onRemove = () =>
    modals.openConfirmModal({
      title: `Удалить источник ${source.id}?`,
      children: <Text size="sm">Источник пропадёт из настроек. Уже собранные вакансии останутся, лента источника будет доступна как выключенная.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => saveSources(configured.filter((_, i) => i !== index), () => navigate('/sources')),
    })

  return (
    <Stack>
      <Sticky py="xs" style={{ borderBottom: '1px solid var(--mantine-color-default-border)' }}>
        <Group justify="space-between" wrap="nowrap">
          <div style={{ minWidth: 0 }}>
            <Group gap="xs" wrap="nowrap">
              <Title order={4} lineClamp={1}>{source.name}</Title>
              <StatusBadge run={last} running={source.running} />
            </Group>
            <Text size="xs" c="dimmed">
              {PLATFORM_LABELS[source.platform] ?? source.platform} · {source.id}
              {!source.enabled && ' · выключен'}
              {!source.in_config && source.has_connector && ' · удалён из настроек'}
            </Text>
          </div>
          <Group gap="xs" wrap="nowrap">
            {source.has_connector && (
              <Button variant="light" leftSection={<IconPlayerPlay size={16} />} disabled={!source.in_config} loading={source.running || run.isPending}
                onClick={() => run.mutate([source.id], { onSuccess: report })}>
                Запустить
              </Button>
            )}
            {draft && <SaveButtons dirty={dirty} saving={save.isPending} onSave={onSave} onCancel={() => setDraft(original)} />}
          </Group>
        </Group>
      </Sticky>
      <SaveErrors error={save.error} onReload={() => (save.reset(), settings.refetch())} />
      {settings.isError && (
        <QueryErrorAlert title="Не удалось загрузить настройки источника" error={settings.error}
          onRetry={() => settings.refetch()} retrying={settings.isFetching} />
      )}

      <Card withBorder>
        <SimpleGrid cols={{ base: 1, sm: 3 }}>
          <Field label="Вакансий">
            <Anchor component={Link} to={`/feed/${source.id}`} size="sm">{source.total}</Anchor>
            {source.new_count > 0 && <Text span size="sm" c="orange" fw={600}> · +{source.new_count}</Text>}
          </Field>
          <Field label="Расписание">{source.schedule ?? '—'}</Field>
          <Field label="Последний прогон">
            {last ? `${formatDate(last.started_at ?? last.requested_at)} (${fromNow(last.finished_at ?? last.requested_at)})` : '—'}
          </Field>
        </SimpleGrid>
        {last && (
          <Stack gap={4} mt="sm">
            <Text size="sm">
              {TRIGGERS[last.trigger] ?? last.trigger}
              {last.status !== 'queued' && ` · ${counters(last)}`}
            </Text>
            {last.error && <Text size="sm" c="red" style={{ overflowWrap: 'anywhere' }}>{last.error}</Text>}
          </Stack>
        )}
        {(source.url || source.search_urls.length > 0) && (
          <Stack gap={2} mt="sm">
            {source.url && <Anchor size="sm" href={source.url} target="_blank" rel="noopener noreferrer">{source.url}</Anchor>}
            {source.search_urls.map((u) => (
              <Anchor key={u.url} size="sm" href={u.url} target="_blank" rel="noopener noreferrer" lineClamp={1}>
                <IconExternalLink size={12} /> Выдача: {u.label}
              </Anchor>
            ))}
          </Stack>
        )}
      </Card>

      {draft && <SourceForm source={draft} defaults={settings.data!.effective} onChange={setDraft} onRemove={onRemove} />}

      <Card withBorder p={0}>
        <Group justify="space-between" p="sm">
          <Title order={5}>Последние прогоны</Title>
          <Anchor component={Link} to={`/runs?source_id=${encodeURIComponent(source.id)}`} size="sm">Вся история</Anchor>
        </Group>
        {runs.data ? <RunsTable runs={runs.data} showSource={false} /> : <Box p="sm"><QueryStatus query={runs} size="sm" py="md" /></Box>}
      </Card>
    </Stack>
  )
}

export function SourcesPage() {
  const { sourceId } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const tab = location.pathname.startsWith('/runs') ? 'runs' : 'sources'
  const sources = useSources(true)
  const settings = useSettings()
  const run = useRunSources()
  const report = useReport()
  const list = sources.data ?? []
  const selected = list.find((s) => s.id === sourceId)

  if (sourceId && sources.data && !selected) return <Navigate to="/sources" replace />
  if (tab === 'sources' && !sourceId && list.length) return <Navigate to={`/sources/${list[0].id}`} replace />

  return (
    <Stack maw={1400}>
      <PageHeader>Источники и прогоны</PageHeader>
      {settings.data?.document.collection?.scheduled === false && (
        <Text size="sm" c="dimmed">Автоматический сбор по расписанию выключен — ручной запуск работает.</Text>
      )}
      <Tabs value={tab} onChange={(v) => navigate(v === 'runs' ? '/runs' : '/sources')}>
        <Tabs.List mb="md">
          <Tabs.Tab value="sources">Источники</Tabs.Tab>
          <Tabs.Tab value="runs">История прогонов</Tabs.Tab>
          <Box ms="auto" pb={6}>
            <Button leftSection={<IconPlayerPlay size={16} />} loading={run.isPending} onClick={() => run.mutate(undefined, { onSuccess: report })}>
              Запустить все
            </Button>
          </Box>
        </Tabs.List>
        <Tabs.Panel value="sources">
          {!sources.data ? <QueryStatus query={sources} /> : (
            <SplitView className="sources-split">
              <Box className="sources-split-list">
                <Stack gap="sm">
                  <Card withBorder p={4}>
                    <SourceGroups sources={list} sortable>
                      {(s) => (
                        <NavLink component={Link} to={`/sources/${s.id}`} active={s.id === sourceId}
                          opacity={s.enabled ? 1 : 0.6}
                          label={<Text size="sm" truncate>{s.name}</Text>}
                          description={s.has_connector ? <Text size="xs" c="dimmed" truncate>{s.id}</Text> : undefined}
                          rightSection={s.has_connector ? <StatusBadge run={s.last_run} running={s.running} /> : undefined} />
                      )}
                    </SourceGroups>
                  </Card>
                  <AddSource settings={settings} />
                  <ManualSourceEditor />
                </Stack>
              </Box>
              <Box className="sources-split-detail">
                {selected && !selected.has_connector && selected.id !== 'manual' ? (
                  <ManualSourceEditor key={selected.id + selected.name} source={selected} />
                ) : selected ? (
                  // Remounted for another source or another version of the file: the draft starts over.
                  <SourceDetail key={`${selected.id}:${settings.data?.version}`} source={selected} settings={settings} />
                ) : (
                  <Text c="dimmed" ta="center" py="xl">Источников нет — добавьте первый</Text>
                )}
              </Box>
            </SplitView>
          )}
        </Tabs.Panel>
        <Tabs.Panel value="runs">{tab === 'runs' && <RunsTab sources={list} />}</Tabs.Panel>
      </Tabs>
    </Stack>
  )
}
