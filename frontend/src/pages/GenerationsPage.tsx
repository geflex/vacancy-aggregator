import { Alert, Anchor, Badge, Box, Button, Card, Checkbox, Code, Collapse, Group, Loader, Modal, Pagination, Rating, ScrollArea, Select, SimpleGrid, Stack, Table, Text, Textarea, Title, Tooltip, UnstyledButton } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconArrowsDiff, IconChevronDown, IconChevronRight, IconTrash } from '@tabler/icons-react'
import { type ReactNode, useEffect, useState } from 'react'
import { Link } from 'react-router'

import { useDeleteGenerations, useGeneration, useGenerations, useGenerationSummary, useLlmConfig, useRateGeneration } from '../api/llm'
import type { Generation, GenerationFilters, GenerationSort, GenerationSummaryRow } from '../api/types'
import { SortHeader } from '../components/CountSortHeader'
import { PageHeader } from '../components/PageHeader'
import { formatDate } from '../lib/format'
import { formatValue, paramsLine, STATUS_COLORS, STATUS_LABELS } from '../lib/llm'
import { clickHint, clickSort, type ColumnKind, type ColumnSort, type SortDir } from '../lib/tableSort'
import { QueryStatus } from '../components/QueryStatus'

const PAGE = 50
const num = (v: number | null, digits = 0) => (v === null ? '—' : v.toFixed(digits))
const seconds = (ms: number | null) => (ms === null ? '—' : `${(ms / 1000).toFixed(1)} с`)

// Sorting by a click on a column header, one column at a time (spec 001 §8.0, 015 §5.2). Neither
// table has an order of its own: a third click turns the column's first direction back on.
const GEN_KINDS: Record<GenerationSort, ColumnKind> = {
  date: 'number', vacancy: 'text', command: 'text', tokens: 'number', duration: 'number', status: 'text', rating: 'number',
}
const firstDir = (kind: ColumnKind): SortDir => (kind === 'text' ? 'asc' : 'desc')

const commandLabel = (g: { command_id: string | null; preset_id: string | null }) =>
  g.command_id ?? (g.preset_id ? `${g.preset_id} · старый пресет` : '—')

type SummarySort = 'command' | 'model' | 'count' | 'rating' | 'tokens' | 'duration' | 'applied' | 'errors'
const SUMMARY_KEYS: Record<SummarySort, (s: GenerationSummaryRow) => string | number | null> = {
  command: (s) => s.command_id,
  model: (s) => s.model,
  count: (s) => s.count,
  rating: (s) => s.avg_rating,
  tokens: (s) => (s.avg_input_tokens === null || s.avg_output_tokens === null ? null : s.avg_input_tokens + s.avg_output_tokens),
  duration: (s) => s.avg_duration_ms,
  applied: (s) => s.applied,
  errors: (s) => s.errors,
}
/** The summary sorted on the client (a row per command and model); empty values go last. */
function sortSummary(rows: GenerationSummaryRow[], sort: ColumnSort<SummarySort>) {
  const key = SUMMARY_KEYS[sort.by]
  const sign = sort.dir === 'asc' ? 1 : -1
  return [...rows].sort((a, b) => {
    const x = key(a)
    const y = key(b)
    if (x === null || y === null) return (x === null ? 1 : 0) - (y === null ? 1 : 0)
    return sign * (typeof x === 'string' ? x.localeCompare(String(y), 'ru') : x - (y as number))
  })
}

/** A header of a table with no own order; `kind` gives the hint and the first direction. */
function header<K extends string>(sort: ColumnSort<K>, setSort: (s: ColumnSort<K>) => void, by: K, label: string, kind: ColumnKind, right = false) {
  const next = clickSort(sort, by, firstDir(kind), false) ?? sort
  return (
    <SortHeader label={label} order={sort.by === by ? sort.dir : null} align={right ? 'right' : 'left'}
      hint={clickHint(next, kind)} onClick={() => setSort(next)} />
  )
}

/** History of cover-letter generations: filters, ratings, side-by-side comparison and a summary
 * per command and model (specs 015 §5.2, 055 §7.3). */
export function GenerationsPage() {
  const config = useLlmConfig()
  const [filters, setFilters] = useState<GenerationFilters>({ sort: 'date', order: 'desc' })
  const [summarySort, setSummarySort] = useState<ColumnSort<SummarySort>>({ by: 'count', dir: 'desc' })
  const [page, setPage] = useState(1)
  const list = useGenerations({ ...filters, limit: PAGE, offset: (page - 1) * PAGE })
  const summary = useGenerationSummary()
  const remove = useDeleteGenerations()
  const [selected, setSelected] = useState<number[]>([])
  const [open, setOpen] = useState<number | null>(null)
  const [comparing, setComparing] = useState(false)

  const items = list.data?.items ?? []
  const total = list.data?.total ?? 0
  const set = (patch: Partial<GenerationFilters>) => {
    setFilters({ ...filters, ...patch })
    setPage(1)
  }
  const toggle = (id: number) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]))
  const byId = new Map(items.map((g) => [g.id, g]))
  const chosen = selected.map((id) => byId.get(id)).filter((g): g is Generation => !!g)

  const deleteSelected = () =>
    modals.openConfirmModal({
      title: `Удалить генерации (${selected.length})?`,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(selected, { onSuccess: () => setSelected([]) }),
    })

  const models = [...new Set((summary.data ?? []).map((s) => s.model))]
  const sort: ColumnSort<GenerationSort> = { by: filters.sort ?? 'date', dir: filters.order ?? 'desc' }
  const setSort = (s: ColumnSort<GenerationSort>) => set({ sort: s.by, order: s.dir })
  const sh = (by: SummarySort, label: string, kind: ColumnKind) =>
    header(summarySort, setSummarySort, by, label, kind, kind !== 'text')
  const gh = (by: GenerationSort, label: string, right = false) => header(sort, setSort, by, label, GEN_KINDS[by], right)
  return (
    <Stack maw={1400}>
      <PageHeader>Генерации писем</PageHeader>

      {(summary.data?.length ?? 0) > 0 && (
        <Card withBorder>
          <Title order={5} mb="xs">Сводка по командам и моделям</Title>
          <Table.ScrollContainer minWidth={800}>
            <Table verticalSpacing={4} highlightOnHover>
              <Table.Thead>
                <Table.Tr>
                  {sh('command', 'Команда', 'text')}
                  {sh('model', 'Модель', 'text')}
                  {sh('count', 'Генераций', 'number')}
                  {sh('rating', 'Оценка', 'number')}
                  {sh('tokens', 'Токены вход / выход', 'number')}
                  {sh('duration', 'Время', 'number')}
                  {sh('applied', 'В откликах', 'number')}
                  {sh('errors', 'Ошибок', 'number')}
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {sortSummary(summary.data!, summarySort).map((s) => (
                  <Table.Tr key={`${s.command_id}|${s.provider_id}|${s.model}`} style={{ cursor: 'pointer' }}
                    onClick={() => set({ command_id: s.command_id ?? undefined, model: s.model })}>
                    <Table.Td>{s.command_id ?? '—'}</Table.Td>
                    <Table.Td><Text size="sm">{s.model}</Text><Text size="xs" c="dimmed">{s.provider_id}</Text></Table.Td>
                    <Table.Td ta="right">{s.count}</Table.Td>
                    <Table.Td ta="right">{s.avg_rating === null ? '—' : `${s.avg_rating.toFixed(1)} (${s.rated})`}</Table.Td>
                    <Table.Td ta="right">{num(s.avg_input_tokens)} / {num(s.avg_output_tokens)}</Table.Td>
                    <Table.Td ta="right">{seconds(s.avg_duration_ms)}</Table.Td>
                    <Table.Td ta="right">{s.applied}</Table.Td>
                    <Table.Td ta="right">{s.errors || '—'}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
      )}

      {/* A table is never on the bare page background (spec 001 §8.0). */}
      <Card withBorder>
      <Title order={5} mb="xs">Генерации ({total})</Title>
      <Group gap="xs" align="flex-end" mb="sm">
        <Select size="xs" w={200} label="Команда" clearable value={filters.command_id ?? null} onChange={(v) => set({ command_id: v ?? undefined })}
          data={(config.data?.commands ?? []).map((c) => ({ value: c.id, label: c.name || c.id }))} />
        <Select size="xs" w={160} label="Провайдер" clearable value={filters.provider_id ?? null} onChange={(v) => set({ provider_id: v ?? undefined })}
          data={(config.data?.providers ?? []).map((p) => ({ value: p.id, label: p.name || p.id }))} />
        <Select size="xs" w={200} label="Модель" clearable searchable value={filters.model ?? null} onChange={(v) => set({ model: v ?? undefined })} data={models} />
        <Select size="xs" w={140} label="Статус" clearable value={filters.status ?? null} onChange={(v) => set({ status: v ?? undefined })}
          data={Object.entries(STATUS_LABELS).map(([value, label]) => ({ value, label }))} />
        <Select size="xs" w={120} label="Оценка от" clearable value={filters.min_rating ? String(filters.min_rating) : null}
          onChange={(v) => set({ min_rating: v ? Number(v) : undefined })} data={['1', '2', '3', '4', '5']} />
        <Group gap="xs" ms="auto">
          <Button size="xs" variant="light" leftSection={<IconArrowsDiff size={14} />} disabled={chosen.length < 2 || chosen.length > 4} onClick={() => setComparing(true)}>
            Сравнить{chosen.length ? ` (${chosen.length})` : ''}
          </Button>
          <Button size="xs" variant="subtle" color="red" leftSection={<IconTrash size={14} />} disabled={selected.length === 0} onClick={deleteSelected}>Удалить</Button>
        </Group>
      </Group>

      {list.data === undefined ? <QueryStatus query={list} /> : items.length === 0 ? (
        <Text c="dimmed" size="sm">Генераций нет. Сопроводительное генерируется в диалоге отклика на вакансию.</Text>
      ) : (
        <Table.ScrollContainer minWidth={1000}>
          <Table verticalSpacing={6} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={32} />
                {gh('date', 'Дата')}
                {gh('vacancy', 'Вакансия')}
                {gh('command', 'Команда · модель')}
                {/* Not sortable: a set of differing parameters, no single value (spec 015 §5.2). */}
                <Table.Th>Параметры</Table.Th>
                {gh('tokens', 'Токены', true)}
                {gh('duration', 'Время', true)}
                {gh('status', 'Статус')}
                {gh('rating', 'Оценка')}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {items.map((g) => (
                <Table.Tr key={g.id} style={{ cursor: 'pointer' }} onClick={() => setOpen(g.id)}>
                  <Table.Td onClick={(e) => e.stopPropagation()}>
                    <Checkbox size="xs" checked={selected.includes(g.id)} onChange={() => toggle(g.id)} />
                  </Table.Td>
                  <Table.Td><Text size="xs">{formatDate(g.created_at)}</Text></Table.Td>
                  <Table.Td maw={260}>
                    {g.vacancy_id ? (
                      <Tooltip label={g.vacancy_title} multiline maw={420} openDelay={500}>
                        <Anchor component={Link} to={`/vacancies/${g.vacancy_id}`} size="sm" lineClamp={1} onClick={(e) => e.stopPropagation()}>{g.vacancy_title}</Anchor>
                      </Tooltip>
                    ) : <Text size="sm" c="dimmed">удалена</Text>}
                    <Text size="xs" c="dimmed">{g.resume_mode === 'variant' ? 'вариант резюме' : `${g.resume_filename} (${g.resume_mode === 'pdf' ? 'PDF файлом' : 'текстом'})`} · {g.lang.toUpperCase()}</Text>
                  </Table.Td>
                  <Table.Td><Text size="sm">{commandLabel(g)}</Text><Text size="xs" c="dimmed">{g.model}</Text></Table.Td>
                  <Table.Td maw={260}>
                    <Tooltip label={paramsLine(g.params)} multiline maw={420} openDelay={500}>
                      <Text size="xs" c="dimmed" lineClamp={2}>{paramsLine(g.params)}</Text>
                    </Tooltip>
                  </Table.Td>
                  <Table.Td ta="right"><Text size="xs">{g.input_tokens ?? '—'} / {g.output_tokens ?? '—'}</Text></Table.Td>
                  <Table.Td ta="right"><Text size="xs">{seconds(g.duration_ms)}</Text></Table.Td>
                  <Table.Td>
                    <Group gap={4}>
                      <Badge size="xs" variant="light" color={STATUS_COLORS[g.status]}>{STATUS_LABELS[g.status]}</Badge>
                      {g.applied && <Badge size="xs" variant="light">в отклике</Badge>}
                    </Group>
                  </Table.Td>
                  <Table.Td>{g.rating ? <Rating size="xs" value={g.rating} readOnly /> : <Text size="xs" c="dimmed">—</Text>}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      {total > PAGE && <Pagination size="sm" mt="sm" total={Math.ceil(total / PAGE)} value={page} onChange={setPage} />}
      </Card>

      <DetailModal id={open} onClose={() => setOpen(null)} />
      <CompareModal opened={comparing} items={chosen} onClose={() => setComparing(false)} />
    </Stack>
  )
}

/** A card in a modal that folds to its title, a chevron on the left (spec 015 §5.2). */
function FoldCard({ title, defaultOpened = false, children }: { title: string; defaultOpened?: boolean; children: ReactNode }) {
  const [opened, setOpened] = useState(defaultOpened)
  return (
    <Card withBorder p="sm">
      <UnstyledButton w="100%" onClick={() => setOpened((o) => !o)}>
        <Group gap={6} wrap="nowrap">
          {opened ? <IconChevronDown size={16} /> : <IconChevronRight size={16} />}
          <Text size="sm" fw={500}>{title}</Text>
        </Group>
      </UnstyledButton>
      <Collapse expanded={opened}><Box mt="xs">{children}</Box></Collapse>
    </Card>
  )
}

function DetailModal({ id, onClose }: { id: number | null; onClose: () => void }) {
  const detail = useGeneration(id)
  const rate = useRateGeneration()
  const remove = useDeleteGenerations()
  const [note, setNote] = useState('')
  const g = detail.data
  useEffect(() => setNote(g?.note ?? ''), [g?.id, g?.note])
  const del = () =>
    modals.openConfirmModal({
      title: 'Удалить генерацию?',
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate([id!], { onSuccess: onClose }),
    })
  return (
    <Modal opened={id !== null} onClose={onClose} size="xl" title={g ? `${commandLabel(g)} · ${g.model} · ${formatDate(g.created_at)}` : 'Генерация'}>
      {!g ? <Loader /> : (
        <Stack gap="sm">
          <Group gap="xs">
            <Badge variant="light" color={STATUS_COLORS[g.status]}>{STATUS_LABELS[g.status]}</Badge>
            {g.applied && <Badge variant="light">в отклике</Badge>}
            <Text size="xs" c="dimmed">токены {g.input_tokens ?? '—'} / {g.output_tokens ?? '—'} · {seconds(g.duration_ms)} · {g.provider_id} ({g.protocol})</Text>
          </Group>
          {g.vacancy_id && <Anchor component={Link} to={`/vacancies/${g.vacancy_id}`} size="sm" onClick={onClose}>{g.vacancy_title}</Anchor>}
          {g.error && <Alert color="red" title="Ошибка">{g.error}</Alert>}
          <Card withBorder p="sm">
            <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{g.output || <Text span c="dimmed">пусто</Text>}</Text>
          </Card>
          <Group gap="sm" align="flex-start">
            <Stack gap={4}>
              <Text size="xs" c="dimmed">Оценка</Text>
              <Rating value={g.rating ?? 0} onChange={(rating) => rate.mutate({ id: g.id, rating: rating || null })} />
              {g.rating && <Anchor size="xs" component="button" onClick={() => rate.mutate({ id: g.id, rating: null })}>снять</Anchor>}
            </Stack>
            <Textarea style={{ flex: 1 }} size="xs" label="Заметка" autosize minRows={2} value={note} onChange={(e) => setNote(e.currentTarget.value)}
              onBlur={() => note !== g.note && rate.mutate({ id: g.id, note })} />
          </Group>
          <FoldCard title="Параметры запроса" defaultOpened><Code block>{JSON.stringify(g.params, null, 2)}</Code></FoldCard>
          <FoldCard title="Системный промпт"><Code block>{g.system_prompt}</Code></FoldCard>
          <FoldCard title="Сообщение пользователя (вакансия и резюме)"><Code block>{g.user_prompt}</Code></FoldCard>
          <Group justify="flex-end">
            <Button size="xs" variant="subtle" color="red" leftSection={<IconTrash size={14} />} onClick={del}>Удалить</Button>
          </Group>
        </Stack>
      )}
    </Modal>
  )
}

/** 2–4 letters side by side; parameters that differ between them are highlighted. */
function CompareModal({ opened, items, onClose }: { opened: boolean; items: Generation[]; onClose: () => void }) {
  const rows = (g: Generation): Record<string, string> => ({
    команда: commandLabel(g),
    провайдер: g.provider_id,
    язык: g.lang,
    ...Object.fromEntries(Object.entries(g.params).filter(([k]) => k !== 'stream').map(([k, v]) => [k, formatValue(v)])),
    токены: `${g.input_tokens ?? '—'} / ${g.output_tokens ?? '—'}`,
    время: seconds(g.duration_ms),
  })
  const all = items.map(rows)
  const keys = [...new Set(all.flatMap((r) => Object.keys(r)))]
  const differs = (k: string) => new Set(all.map((r) => r[k] ?? '∅')).size > 1
  return (
    <Modal opened={opened} onClose={onClose} fullScreen title="Сравнение генераций">
      <ScrollArea>
        <SimpleGrid cols={items.length} spacing="md" miw={items.length * 320}>
          {items.map((g, i) => (
            <Stack key={g.id} gap="xs">
              <Group justify="space-between">
                <Text fw={500} size="sm">{commandLabel(g)} · {g.model}</Text>
                {g.rating ? <Rating size="xs" value={g.rating} readOnly /> : null}
              </Group>
              <Text size="xs" c="dimmed">{formatDate(g.created_at)} · {g.vacancy_title ?? '—'}</Text>
              <Card withBorder p="sm" mih={200}>
                <Text size="sm" style={{ whiteSpace: 'pre-wrap' }} c={g.error ? 'red' : undefined}>{g.error ?? g.output}</Text>
              </Card>
              <Table.ScrollContainer minWidth={360}>
                <Table verticalSpacing={2} fz="xs">
                  <Table.Tbody>
                    {keys.map((k) => (
                      <Table.Tr key={k} bg={differs(k) ? 'var(--mantine-color-yellow-light)' : undefined}>
                        <Table.Td c="dimmed" w="40%">{k}</Table.Td>
                        <Table.Td style={{ wordBreak: 'break-all' }}>{all[i][k] ?? '—'}</Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
            </Stack>
          ))}
        </SimpleGrid>
      </ScrollArea>
    </Modal>
  )
}
