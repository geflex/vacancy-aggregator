import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Center,
  Grid,
  Group,
  Loader,
  NumberInput,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Table,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import {
  IconArrowBackUp,
  IconArrowLeft,
  IconArrowRight,
  IconCheck,
  IconExternalLink,
  IconLink,
  IconLinkOff,
  IconPencil,
  IconPlayerTrackNext,
  IconStar,
  IconStarFilled,
  IconX,
} from '@tabler/icons-react'
import { useMutation } from '@tanstack/react-query'
import { diffLines, diffWords } from 'diff'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { api } from '../api/client'
import { useCompare, useFields, useInvalidateVacancies } from '../api/hooks'
import type { CompareField, CompareOut, CompareVacancy, FieldOut, MergeStatus, PendingNext } from '../api/types'
import { Editor } from '../components/MetadataTable'
import { type Row, sideBySide } from '../lib/linediff'
import { PageHeader } from '../components/PageHeader'
import { Sticky } from '../components/SettingsForm'
import { SALARY_KEYS, confirmUnlink, differs } from '../components/Positions'
import { PLATFORM_LABELS, formatDate, formatSalary, formatValue, valueLabel } from '../lib/format'
import { QueryErrorAlert, QueryStatus } from '../components/QueryStatus'

const STATUS: Record<MergeStatus, { label: string; color: string; hint: string }> = {
  same: { label: 'совпадает', color: 'gray', hint: 'Значения одинаковые' },
  filled: { label: 'заполнено', color: 'teal', hint: 'Заполнено только у одной вакансии — берётся оно' },
  union: { label: 'объединено', color: 'blue', hint: 'Списки объединены без повторов' },
  by_trust: { label: 'по доверию', color: 'cyan', hint: 'Взято более надёжное: ручное > площадка > из текста' },
  differs: { label: 'расходится', color: 'gray', hint: 'Данные публикации, а не позиции: берётся у основной' },
  conflict: { label: 'конфликт', color: 'red', hint: 'Значения расходятся — выберите сторону или задайте своё' },
  resolved: { label: 'разрешено', color: 'violet', hint: 'Значение позиции выбрано вручную' },
  empty: { label: 'пусто', color: 'gray', hint: 'Не заполнено ни у одной' },
}
const TIER: Record<number, { label: string; color: string } | undefined> = {
  3: { label: 'вручную', color: 'orange' },
  1: { label: 'из текста', color: 'gray' },
}

function show(field: CompareField, value: unknown): string {
  if (field.key === 'salary') return value ? formatSalary(value as Record<string, unknown>) ?? '—' : '—'
  return value === undefined || value === null ? '—' : formatValue(field.key, value)
}

function useAction() {
  const invalidate = useInvalidateVacancies()
  return useMutation({
    mutationFn: ({ path, method, json }: { path: string; method: string; json?: unknown }) => api<unknown>(path, { method, json }),
    onSuccess: () => invalidate(),
  })
}

/** Salary as one value: from, to, currency, period, gross (spec 006 §3.2 p.5). */
function SalaryEditor({ initial, onSave, onCancel }: {
  initial: Record<string, unknown> | null
  onSave: (v: Record<string, unknown> | null) => void
  onCancel: () => void
}) {
  const [v, setV] = useState<Record<string, unknown>>(initial ?? {})
  const set = (k: string, value: unknown) => setV((old) => ({ ...old, [k]: value === '' ? null : value }))
  const cleaned = () => {
    const out = Object.fromEntries(Object.entries(v).filter(([, x]) => x != null && x !== ''))
    return Object.keys(out).length ? out : null
  }
  return (
    <Stack gap={4}>
      <Group gap={4} wrap="nowrap">
        <NumberInput size="xs" placeholder="от" thousandSeparator=" " value={(v.salary_from as number) ?? ''} onChange={(x) => set('salary_from', x)} />
        <NumberInput size="xs" placeholder="до" thousandSeparator=" " value={(v.salary_to as number) ?? ''} onChange={(x) => set('salary_to', x)} />
        <TextInput size="xs" w={70} placeholder="RUB" value={(v.salary_currency as string) ?? ''} onChange={(e) => set('salary_currency', e.currentTarget.value)} />
      </Group>
      <Group gap={4} wrap="nowrap">
        <Select size="xs" placeholder="период" clearable value={(v.salary_period as string) ?? null} onChange={(x) => set('salary_period', x)}
          data={['month', 'year', 'hour', 'unit'].map((p) => ({ value: p, label: valueLabel('salary_period', p) }))} />
        <Select size="xs" placeholder="gross/net" clearable value={v.salary_gross == null ? null : String(v.salary_gross)}
          onChange={(x) => set('salary_gross', x == null ? null : x === 'true')}
          data={[{ value: 'true', label: 'gross' }, { value: 'false', label: 'net' }]} />
        <ActionIcon color="green" variant="light" onClick={() => onSave(cleaned())}><IconCheck size={14} /></ActionIcon>
        <ActionIcon color="gray" variant="subtle" onClick={onCancel}><IconX size={14} /></ActionIcon>
      </Group>
    </Stack>
  )
}

function FieldEditor({ field, spec, initial, onSave, onCancel }: {
  field: CompareField
  spec?: FieldOut
  initial: unknown
  onSave: (v: unknown) => void
  onCancel: () => void
}) {
  if (field.key === 'salary') {
    return <SalaryEditor initial={initial as Record<string, unknown> | null} onSave={onSave} onCancel={onCancel} />
  }
  const type = spec?.type ?? (Array.isArray(initial) ? 'string_list' : typeof initial === 'number' ? 'number' : 'string')
  return <Editor type={type} values={spec?.values ?? []} field={field.key} initial={initial} onSave={onSave} onCancel={onCancel} />
}

/** A vacancy's value: the tier mark, editing it is the vacancy's manual override. */
function SideCell({ field, spec, vacancy, editing, setEditing, onSave }: {
  field: CompareField
  spec?: FieldOut
  vacancy: CompareVacancy
  editing: boolean
  setEditing: (on: boolean) => void
  onSave: (v: unknown) => void
}) {
  const own = field.values[vacancy.id]
  const tier = own && own.value != null ? TIER[own.tier] : undefined
  if (editing) {
    return <FieldEditor field={field} spec={spec} initial={own?.value ?? null} onSave={onSave} onCancel={() => setEditing(false)} />
  }
  return (
    <Group gap={6} wrap="nowrap" justify="space-between">
      <Group gap={6}>
        <Text size="sm" c={own?.value == null ? 'dimmed' : undefined}>{show(field, own?.value)}</Text>
        {tier && <Badge size="xs" variant="light" color={tier.color}>{tier.label}</Badge>}
      </Group>
      <Tooltip label="Изменить у этой вакансии">
        <ActionIcon size="sm" variant="subtle" className="row-action" onClick={() => setEditing(true)}><IconPencil size={14} /></ActionIcon>
      </Tooltip>
    </Group>
  )
}

/** The position's value: take a side, set one by hand, back to the automatic merge (006 §3.3). */
function ResultCell({ field, spec, data, left, right, editing, setEditing, act }: {
  field: CompareField
  spec?: FieldOut
  data: CompareOut
  left: CompareVacancy
  right: CompareVacancy
  editing: boolean
  setEditing: (on: boolean) => void
  act: (method: string, json?: unknown) => void
}) {
  const status = STATUS[field.status]
  const from = field.resolution && 'from' in field.resolution ? field.resolution.from : null
  if (editing) {
    return <FieldEditor field={field} spec={spec} initial={field.value ?? null} onSave={(v) => (act('PUT', { value: v }), setEditing(false))} onCancel={() => setEditing(false)} />
  }
  return (
    <Group gap={4} wrap="nowrap" justify="space-between">
      {data.same_position && (
        <Tooltip label="Взять значение слева">
          <ActionIcon size="sm" variant={from === left.id ? 'filled' : 'subtle'} onClick={() => act('PUT', { from: left.id })}><IconArrowLeft size={14} /></ActionIcon>
        </Tooltip>
      )}
      <Stack gap={2} align="center" style={{ flex: 1, minWidth: 0 }}>
        <Text size="sm" fw={500} ta="center" c={field.value == null ? 'dimmed' : undefined}>{show(field, field.value)}</Text>
        <Group gap={4}>
          <Tooltip label={status.hint}><Badge size="xs" variant="light" color={status.color}>{status.label}</Badge></Tooltip>
          {data.same_position && (
            <Tooltip label="Задать значение позиции вручную">
              <ActionIcon size="xs" variant="subtle" className="row-action" onClick={() => setEditing(true)}><IconPencil size={12} /></ActionIcon>
            </Tooltip>
          )}
          {field.resolution && (
            <Tooltip label="Снять разрешение — вернуть автоматическое слияние">
              <ActionIcon size="xs" variant="subtle" color="orange" onClick={() => act('DELETE')}><IconArrowBackUp size={12} /></ActionIcon>
            </Tooltip>
          )}
        </Group>
      </Stack>
      {data.same_position && (
        <Tooltip label="Взять значение справа">
          <ActionIcon size="sm" variant={from === right.id ? 'filled' : 'subtle'} onClick={() => act('PUT', { from: right.id })}><IconArrowRight size={14} /></ActionIcon>
        </Tooltip>
      )}
    </Group>
  )
}

function Head({ vacancy, label, onCanonical }: { vacancy: CompareVacancy; label: string; onCanonical?: () => void }) {
  return (
    <Stack gap={2}>
      <Group gap={4} wrap="nowrap">
        {onCanonical && (
          <Tooltip label={vacancy.is_canonical ? 'Основная — показывается в общей ленте' : 'Сделать основной'}>
            <ActionIcon size="sm" variant="subtle" color="yellow" onClick={() => !vacancy.is_canonical && onCanonical()}>
              {vacancy.is_canonical ? <IconStarFilled size={14} /> : <IconStar size={14} />}
            </ActionIcon>
          </Tooltip>
        )}
        <Text size="xs" c="dimmed">{label}</Text>
        <Anchor component={Link} to={`/vacancies/${vacancy.id}`} size="sm" fw={600} lineClamp={1}>#{vacancy.id}</Anchor>
        {vacancy.url && <Anchor href={vacancy.url} target="_blank" rel="noopener noreferrer" c="dimmed"><IconExternalLink size={14} /></Anchor>}
      </Group>
      <Text size="xs" c="dimmed">
        {vacancy.platform === 'telegram' ? vacancy.source_name : PLATFORM_LABELS[vacancy.platform] ?? vacancy.source_name} · {formatDate(vacancy.published_at)}
      </Text>
      <Group gap={4}>
        {vacancy.is_archived && <Badge size="xs" color="gray">архив</Badge>}
        {vacancy.link_pending && (
          <Badge size="xs" color="orange" variant="light">
            не подтверждена{vacancy.link_score != null && `, ${Math.round(vacancy.link_score * 100)}%`}
          </Badge>
        )}
      </Group>
    </Stack>
  )
}

type DiffMode = 'vscode' | 'words' | 'lines'

/** Lines aligned side by side, changes inside a line highlighted (like VS Code's diff). */
function AlignedDiff({ left, right }: { left: string; right: string }) {
  const rows = useMemo(() => sideBySide(left, right), [left, right])
  const cell = (line: Row['left'], side: 'left' | 'right', kind: Row['kind']) => {
    if (!line) return [<td key={`${side}n`} className="ld-num ld-filler" />, <td key={side} className="ld-filler" />]
    return [
      <td key={`${side}n`} className="ld-num">{line.n}</td>,
      <td key={side} className={kind === 'changed' ? `ld-${side}` : undefined}>
        {line.segments.map((s, i) => <span key={i} className={s.changed ? `ld-${side}-mark` : undefined}>{s.text}</span>)}
      </td>,
    ]
  }
  if (!rows.length) return <Text size="sm" c="dimmed">Описаний нет</Text>
  return (
    <table className="line-diff">
      <colgroup><col width={36} /><col /><col width={36} /><col /></colgroup>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>
            {cell(r.left, 'left', r.kind)}
            {cell(r.right, 'right', r.kind)}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** The two descriptions compared (spec 006 §4); each side can be edited or reset in place. */
function DescriptionDiff({ left, right, onSave, onReset }: {
  left: CompareVacancy
  right: CompareVacancy
  onSave: (v: CompareVacancy, text: string) => Promise<unknown>
  onReset: (v: CompareVacancy) => void
}) {
  const [mode, setMode] = useState<DiffMode>('vscode')
  const [draft, setDraft] = useState<{ id: number; text: string } | null>(null)
  const parts = useMemo(
    () =>
      mode === 'words'
        ? diffWords(left.description_text, right.description_text)
        : diffLines(left.description_text, right.description_text),
    [mode, left.description_text, right.description_text],
  )
  const head = (v: CompareVacancy) => (
    <Group gap="xs" justify="flex-end">
      {v.platform_description_text !== null && <Badge size="sm" variant="light" color="orange" mr="auto">изменено вручную</Badge>}
      <Tooltip label="Изменить описание"><ActionIcon variant="subtle" onClick={() => setDraft({ id: v.id, text: v.description_text })}><IconPencil size={16} /></ActionIcon></Tooltip>
      {v.platform_description_text !== null && (
        <Tooltip label="Вернуть описание с площадки"><ActionIcon variant="subtle" color="orange" onClick={() => onReset(v)}><IconArrowBackUp size={16} /></ActionIcon></Tooltip>
      )}
    </Group>
  )
  const editor = (v: CompareVacancy) =>
    draft?.id === v.id && (
      <Stack gap="xs">
        <Textarea autosize minRows={10} maxRows={40} value={draft.text} onChange={(e) => setDraft({ id: v.id, text: e.currentTarget.value })} autoFocus />
        <Group gap="xs">
          <Button size="xs" disabled={!draft.text.trim()} onClick={() => onSave(v, draft.text).then(() => setDraft(null))}>Сохранить</Button>
          <Button size="xs" variant="subtle" onClick={() => setDraft(null)}>Отмена</Button>
        </Group>
      </Stack>
    )
  const text = (v: CompareVacancy, own: 'removed' | 'added') => {
    const color = own === 'removed' ? 'var(--mantine-color-red-light)' : 'var(--mantine-color-green-light)'
    return (
      editor(v) || (
        <Text size="sm" className="description plain-text">
          {v.description_text
            ? parts.filter((p) => !(own === 'removed' ? p.added : p.removed)).map((p, i) => (
                <span key={i} style={p[own] ? { background: color, borderRadius: 2 } : undefined}>{p.value}</span>
              ))
            : 'Описания нет'}
        </Text>
      )
    )
  }
  const editing = draft !== null
  return (
    <Card withBorder>
      <Group justify="space-between" mb="sm">
        <Title order={5}>Описание</Title>
        <SegmentedControl size="xs" value={mode} onChange={(v) => setMode(v as DiffMode)}
          data={[{ value: 'vscode', label: 'как в VS Code' }, { value: 'words', label: 'по словам' }, { value: 'lines', label: 'по строкам' }]} />
      </Group>
      <Grid gap="lg">
        <Grid.Col span={6}>{head(left)}</Grid.Col>
        <Grid.Col span={6}>{head(right)}</Grid.Col>
        {mode === 'vscode' && !editing ? (
          <Grid.Col span={12}><AlignedDiff left={left.description_text} right={right.description_text} /></Grid.Col>
        ) : (
          <>
            <Grid.Col span={6}>{text(left, 'removed')}</Grid.Col>
            <Grid.Col span={6}>{text(right, 'added')}</Grid.Col>
          </>
        )}
      </Grid>
    </Card>
  )
}

/** Without `ids`: the next position with unconfirmed vacancies (the confirmation queue). */
function useQueue(enabled: boolean, after: number, go: (next: PendingNext | null) => void) {
  const started = useRef(false)
  const [error, setError] = useState<unknown>(null)
  const fetchNext = useCallback(
    () => api<PendingNext | null>(`/groups/pending/next?after=${after}`).then(go, setError),
    [after, go],
  )
  useEffect(() => {
    if (!enabled || started.current) return
    started.current = true
    fetchNext()
  }, [enabled, fetchNext])
  return { error, retry: () => (setError(null), fetchNext()) }
}

export function ComparePage() {
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const ids = (params.get('ids') ?? '').split(',').map(Number).filter((n) => n > 0)
  const queue = params.get('queue') === '1'
  const [queueEmpty, setQueueEmpty] = useState(false)
  const goNext = (next: PendingNext | null) => {
    if (next) setParams({ ids: next.ids.join(','), queue: '1' })
    else setQueueEmpty(true)
  }
  const queueNext = useQueue(queue && ids.length < 2, 0, goNext)

  const compare = useCompare(ids)
  const fields = useFields()
  const action = useAction()
  const [onlyDiff, setOnlyDiff] = useState(false)
  const [editing, setEditing] = useState<string | null>(null)
  const rows = useRef<Record<string, HTMLTableRowElement | null>>({})
  const [conflictAt, setConflictAt] = useState(-1)

  if (queueEmpty) return <Alert color="green" maw={600}>Неподтверждённых автоссылок нет</Alert>
  if (ids.length < 2 && queue && queueNext.error) return <QueryErrorAlert error={queueNext.error} onRetry={queueNext.retry} />
  if (ids.length < 2) return queue ? <Center py="xl"><Loader /></Center> : <Alert color="red">Нужны две вакансии: /compare?ids=A,B</Alert>
  if (compare.data === undefined) return <QueryStatus query={compare} />
  const data = compare.data
  const byId = new Map(data.vacancies.map((v) => [v.id, v]))
  const left = byId.get(ids[0])!
  const right = byId.get(ids[1])!
  const specs = new Map((fields.data ?? []).map((f) => [f.name, f]))
  const run = (path: string, method: string, json?: unknown) => action.mutateAsync({ path, method, json })
  const setSide = (v: CompareVacancy, key: string, value: unknown) => {
    if (key !== 'salary') return run(`/vacancies/${v.id}/metadata`, 'PATCH', { set: { [key]: value } })
    const salary = (value ?? {}) as Record<string, unknown>
    const own = (data.fields.find((f) => f.key === 'salary')?.values[v.id]?.value ?? {}) as Record<string, unknown>
    const set = Object.fromEntries(SALARY_KEYS.filter((k) => salary[k] !== own[k]).map((k) => [k, salary[k] ?? null]))
    return run(`/vacancies/${v.id}/metadata`, 'PATCH', { set })
  }
  const resolve = (key: string) => (method: string, json?: unknown) =>
    run(`/groups/${data.group_id}/resolutions/${key}`, method, json)
  const pick = (side: 0 | 1, id: string | null) => {
    if (!id) return
    const next = [...ids.slice(0, 2)]
    next[side] = Number(id)
    if (next[0] !== next[1]) setParams({ ids: next.join(','), ...(queue ? { queue: '1' } : {}) })
  }
  const options = data.vacancies.map((v) => ({ value: String(v.id), label: `#${v.id} · ${v.source_name} · ${v.title}` }))
  const visible = data.fields.filter((f) => f.status !== 'empty' && (!onlyDiff || !['same'].includes(f.status)))
  const conflicts = data.fields.filter((f) => f.status === 'conflict').map((f) => f.key)
  const nextConflict = () => {
    const i = (conflictAt + 1) % conflicts.length
    setConflictAt(i)
    rows.current[conflicts[i]]?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
  const titleDiffers = differs(left.title, right.title)
  const next = () => api<PendingNext | null>(`/groups/pending/next?after=${data.group_id ?? 0}`).then(goNext)
  const pending = [left, right].find((v) => v.link_pending)

  return (
    <Stack gap="sm" maw={1400}>
      <PageHeader>Сравнение вакансий</PageHeader>
      {/* Pinned with the actions while the table and the diff scroll (spec 006 §4). */}
      <Sticky py="xs">
        <Group justify="space-between">
          <Group gap="xs">
            {data.similarity != null && <Badge variant="light">похожесть текста {Math.round(data.similarity * 100)}%</Badge>}
            {data.same_position ? (
              <Badge variant="light" color={conflicts.length ? 'red' : 'green'}>
                {conflicts.length ? `конфликтов: ${conflicts.length}` : 'конфликтов нет'}
              </Badge>
            ) : (
              <Text size="sm" c="dimmed">
                Разные позиции. При линковке: заполнится {data.preview.filled}, объединится {data.preview.union}, конфликтов{' '}
                {data.preview.conflicts}
              </Text>
            )}
            <Switch size="xs" label="Только различия" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.currentTarget.checked)} />
          </Group>
          <Group gap="xs">
            {conflicts.length > 0 && data.same_position && (
              <Button size="xs" variant="subtle" onClick={nextConflict}>К следующему конфликту</Button>
            )}
            {queue && data.group_id != null && (
              <Button size="xs" variant="light" rightSection={<IconPlayerTrackNext size={14} />}
                onClick={next}>
                Следующая
              </Button>
            )}
            {!data.same_position ? (
              <Button size="xs" leftSection={<IconLink size={14} />} loading={action.isPending}
                onClick={() => run(`/vacancies/${left.id}/links`, 'POST', { other_id: right.id })}>
                Слинковать
              </Button>
            ) : (
              <>
                {pending && (
                  <>
                    <Button size="xs" color="green" leftSection={<IconCheck size={14} />}
                      onClick={() => run(`/vacancies/${pending.id}/link/confirm`, 'POST').then(() => (queue ? next() : undefined))}>
                      Подтвердить #{pending.id}
                    </Button>
                    <Button size="xs" color="red" variant="light" leftSection={<IconX size={14} />}
                      onClick={() => run(`/vacancies/${pending.id}/link/reject`, 'POST').then(() => (queue ? next() : navigate(`/vacancies/${left.id === pending.id ? right.id : left.id}`)))}>
                      Не дубль
                    </Button>
                  </>
                )}
                {!pending && (
                  <Button size="xs" variant="default" leftSection={<IconLinkOff size={14} />}
                    onClick={() => confirmUnlink((keep) => run(`/vacancies/${right.id}/group?keep_values=${keep}`, 'DELETE'))}>
                    Отлинковать #{right.id}
                  </Button>
                )}
              </>
            )}
          </Group>
        </Group>
      </Sticky>

      <Card withBorder p={0}>
        <Table.ScrollContainer minWidth={700}>
          <Table layout="fixed" verticalSpacing={6} className="compare-table">
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={130} />
                <Table.Th>
                  <Stack gap={4}>
                    <Select size="xs" data={options} value={String(left.id)} onChange={(v) => pick(0, v)} searchable />
                    <Head vacancy={left} label="слева" onCanonical={data.same_position ? () => run(`/groups/${data.group_id}/canonical`, 'POST', { other_id: left.id }) : undefined} />
                  </Stack>
                </Table.Th>
                <Table.Th>
                  <Stack gap={4} align="center">
                    <Text fw={600}>Позиция</Text>
                    {data.same_position ? (
                      conflicts.length > 0 && (
                        <Group gap={4}>
                          <Button size="compact-xs" variant="light" leftSection={<IconArrowLeft size={12} />}
                            onClick={() => run(`/groups/${data.group_id}/resolutions`, 'POST', { from: left.id })}>Принять всё слева</Button>
                          <Button size="compact-xs" variant="light" rightSection={<IconArrowRight size={12} />}
                            onClick={() => run(`/groups/${data.group_id}/resolutions`, 'POST', { from: right.id })}>Принять всё справа</Button>
                        </Group>
                      )
                    ) : (
                      <Text size="xs" c="dimmed">превью слияния</Text>
                    )}
                  </Stack>
                </Table.Th>
                <Table.Th>
                  <Stack gap={4}>
                    <Select size="xs" data={options} value={String(right.id)} onChange={(v) => pick(1, v)} searchable />
                    <Head vacancy={right} label="справа" onCanonical={data.same_position ? () => run(`/groups/${data.group_id}/canonical`, 'POST', { other_id: right.id }) : undefined} />
                  </Stack>
                </Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {(!onlyDiff || titleDiffers) && (
                <Table.Tr className={titleDiffers ? 'compare-differs' : undefined}>
                  <Table.Td><Text size="sm" c="dimmed">Заголовок</Text></Table.Td>
                  {[left, right].map((v, i) => {
                    const cell = (
                      <Table.Td key={v.id}>
                        {editing === `title:${v.id}` ? (
                          <Editor type="string" values={[]} field="title" initial={v.title}
                            onSave={(t) => t && String(t).trim() && run(`/vacancies/${v.id}/metadata`, 'PATCH', { set: { title: t } }).then(() => setEditing(null))}
                            onCancel={() => setEditing(null)} />
                        ) : (
                          <Group gap={4} wrap="nowrap" justify="space-between">
                            <Text size="sm" fw={500}>{v.title}</Text>
                            <Group gap={2} wrap="nowrap">
                              <ActionIcon size="sm" variant="subtle" className="row-action" onClick={() => setEditing(`title:${v.id}`)}><IconPencil size={14} /></ActionIcon>
                              {v.title !== v.platform_title && (
                                <Tooltip label={`Вернуть заголовок с площадки: «${v.platform_title}»`}>
                                  <ActionIcon size="sm" variant="subtle" color="orange" onClick={() => run(`/vacancies/${v.id}/metadata`, 'PATCH', { reset: ['title'] })}><IconArrowBackUp size={14} /></ActionIcon>
                                </Tooltip>
                              )}
                            </Group>
                          </Group>
                        )}
                      </Table.Td>
                    )
                    const canonical = data.vacancies.find((x) => x.is_canonical && x.group_id === left.group_id) ?? left
                    return i === 0 ? [cell, <Table.Td key="result"><Text size="sm" ta="center" c="dimmed">{canonical.title}</Text></Table.Td>] : cell
                  })}
                </Table.Tr>
              )}
              {visible.map((f) => (
                <Table.Tr key={f.key} ref={(el) => { rows.current[f.key] = el }}
                  className={f.status === 'conflict' ? 'compare-conflict' : f.status !== 'same' ? 'compare-differs' : undefined}>
                  <Table.Td><Text size="sm" c="dimmed">{f.label}</Text></Table.Td>
                  <Table.Td>
                    <SideCell field={f} spec={specs.get(f.key)} vacancy={left} editing={editing === `${f.key}:${left.id}`}
                      setEditing={(on) => setEditing(on ? `${f.key}:${left.id}` : null)}
                      onSave={(v) => setSide(left, f.key, v).then(() => setEditing(null))} />
                  </Table.Td>
                  <Table.Td>
                    <ResultCell field={f} spec={specs.get(f.key)} data={data} left={left} right={right}
                      editing={editing === `${f.key}:result`} setEditing={(on) => setEditing(on ? `${f.key}:result` : null)}
                      act={(method, json) => resolve(f.key)(method, json)} />
                  </Table.Td>
                  <Table.Td>
                    <SideCell field={f} spec={specs.get(f.key)} vacancy={right} editing={editing === `${f.key}:${right.id}`}
                      setEditing={(on) => setEditing(on ? `${f.key}:${right.id}` : null)}
                      onSave={(v) => setSide(right, f.key, v).then(() => setEditing(null))} />
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>

      <DescriptionDiff left={left} right={right}
        onSave={(v, text) => run(`/vacancies/${v.id}/metadata`, 'PATCH', { set: { description_text: text } })}
        onReset={(v) => run(`/vacancies/${v.id}/metadata`, 'PATCH', { reset: ['description_text'] })} />
    </Stack>
  )
}
