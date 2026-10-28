import {
  ActionIcon,
  Alert,
  Anchor,
  Button,
  Card,
  Center,
  Checkbox,
  Group,
  JsonInput,
  Loader,
  MultiSelect,
  NumberInput,
  Pagination,
  Select,
  SimpleGrid,
  Slider,
  Stack,
  Switch,
  Table,
  Tabs,
  TagsInput,
  Text,
  TextInput,
  Title,
} from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { yaml } from '@codemirror/lang-yaml'
import CodeMirror from '@uiw/react-codemirror'
import { IconDeviceFloppy, IconPlus, IconTrash } from '@tabler/icons-react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'

import { ApiError, api, toQuery } from '../api/client'
import { useAreas, useDedupStatus, useExclusions, useInvalidateVacancies, useSaveSettings, useSettings, useSources } from '../api/hooks'
import type { Area, SettingsDocument, SourceDocument } from '../api/types'
import { PLATFORM_LABELS, formatDate } from '../lib/format'

type Doc = Record<string, any>

/** Set a nested key; empty values remove the key so the YAML falls back to defaults. */
/** `null` removes the key too, unless `keepNull` (an explicit `null` in YAML, e.g. "off"). */
function setPath(doc: Doc, path: string[], value: unknown, keepNull = false): Doc {
  const copy: Doc = structuredClone(doc)
  let node = copy
  for (const key of path.slice(0, -1)) node = node[key] ??= {}
  const last = path[path.length - 1]
  const empty = value === undefined || (value === null && !keepNull) || value === '' || (Array.isArray(value) && !value.length && last !== 'keywords')
  if (empty) delete node[last]
  else node[last] = value
  return copy
}

function SaveErrors({ error, onReload }: { error: unknown; onReload?: () => void }) {
  if (!error) return null
  const e = error as ApiError
  return (
    <Alert color="red" title={e.message}>
      {e.errors?.map((x) => <Text key={x} size="sm">{x}</Text>)}
      {e.status === 409 && onReload && (
        <Button size="xs" mt="xs" variant="white" color="red" onClick={onReload}>
          Загрузить актуальные (несохранённые правки на этой вкладке пропадут)
        </Button>
      )}
    </Alert>
  )
}

/** request_delay = [min, max]; clearing both removes the key (default or the global value). */
function DelayInput({ value, onChange, placeholder }: {
  value: [number, number] | undefined
  onChange: (v: [number, number] | undefined) => void
  placeholder: [number, number]
}) {
  const [low, high] = value ?? [undefined, undefined]
  const update = (i: 0 | 1, v: string | number) => {
    const next: (number | undefined)[] = [low, high]
    next[i] = v === '' ? undefined : Number(v)
    if (next[0] === undefined && next[1] === undefined) onChange(undefined)
    else onChange([next[0] ?? next[1]!, next[1] ?? next[0]!])
  }
  return (
    <Group grow gap="xs" align="end">
      <NumberInput label="Пауза между страницами, с" description="от" min={0} max={300} step={0.5} decimalScale={1}
        placeholder={String(placeholder[0])} value={low ?? ''} onChange={(v) => update(0, v)} />
      <NumberInput description="до" min={0} max={300} step={0.5} decimalScale={1}
        placeholder={String(placeholder[1])} value={high ?? ''} onChange={(v) => update(1, v)} />
    </Group>
  )
}

/** Auto-linking settings (spec 004 §3.1) with a preview by the stored pairs and the recomputation status. */
function AutoLinkSettings({ dedup, set }: { dedup: Doc; set: (path: string, value: unknown, keepNull?: boolean) => void }) {
  const off = dedup.auto_link_threshold === null
  const threshold: number = dedup.auto_link_threshold ?? 0.7
  const sameCompany: boolean = dedup.auto_link_same_company_only ?? false
  const [debounced] = useDebouncedValue(threshold, 300)
  const preview = useQuery({
    queryKey: ['dedup-preview', debounced, sameCompany],
    queryFn: () => api<{ vacancies: number }>(`/dedup/preview${toQuery({ threshold: debounced, same_company_only: sameCompany })}`),
    enabled: !off,
  })
  const status = useDedupStatus().data
  return (
    <Stack gap="xs">
      <Group justify="space-between">
        <Text size="sm" fw={500}>Автолинковка: {off ? 'выключена' : `от ${Math.round(threshold * 100)}%`}</Text>
        <Switch size="xs" label="Включена" checked={!off}
          onChange={(e) => set('dedup.auto_link_threshold', e.currentTarget.checked ? undefined : null, true)} />
      </Group>
      <Slider min={dedup.similarity_threshold ?? 0.6} max={1} step={0.01} value={threshold} disabled={off}
        onChange={(v) => set('dedup.auto_link_threshold', v)} label={(v) => `${Math.round(v * 100)}%`} />
      <Checkbox size="xs" label="Только если компании не различаются" disabled={off} checked={sameCompany}
        onChange={(e) => set('dedup.auto_link_same_company_only', e.currentTarget.checked || undefined)} />
      <Text size="xs" c="dimmed">
        Слинкованные автоматически ждут подтверждения; вакансии без описания не линкуются.
        {!off && preview.data && ` При этом пороге слинкуется ещё вакансий: ${preview.data.vacancies}.`}
        {status && status.stale > 0 && ` Пересчёт похожих: ${status.total - status.stale} из ${status.total}.`}
      </Text>
    </Stack>
  )
}

function GeneralTab({ doc, setDoc }: { doc: Doc; setDoc: (d: Doc) => void }) {
  const set = (path: string, value: unknown, keepNull = false) => setDoc(setPath(doc, path.split('.'), value, keepNull))
  const n = doc.notifications ?? {}
  return (
    <Stack>
      <Card withBorder>
        <Title order={5} mb="sm">Ключевые слова</Title>
        <SimpleGrid cols={{ base: 1, md: 2 }}>
          <TagsInput label="Искать" description="Вакансия сохраняется, если есть хотя бы одно слово или фраза (с учётом словоформ)"
            value={doc.keywords ?? []} onChange={(v) => set('keywords', v)} />
          <TagsInput label="Исключать" description="Вакансии с этими словами не сохраняются"
            value={doc.exclude_keywords ?? []} onChange={(v) => set('exclude_keywords', v)} />
        </SimpleGrid>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Сбор</Title>
        <SimpleGrid cols={{ base: 1, md: 4 }}>
          <TextInput label="Расписание по умолчанию" description="интервал (2h) от начала прошлого прогона или cron" placeholder="2h"
            value={doc.default_schedule ?? ''} onChange={(e) => set('default_schedule', e.currentTarget.value)} />
          <TextInput label="Разброс запуска" description="± случайно к каждому запуску: 20m" placeholder="нет"
            value={doc.schedule_jitter ?? ''} onChange={(e) => set('schedule_jitter', e.currentTarget.value)} />
          <TextInput label="Не собирать вакансии старше" description="на всех прогонах: 7d, 30d" placeholder="30d"
            value={doc.max_age ?? ''} onChange={(e) => set('max_age', e.currentTarget.value)} />
          <NumberInput label="Макс. вакансий в первом прогоне" placeholder="500" min={1} value={doc.initial_max_items ?? ''}
            onChange={(v) => set('initial_max_items', v === '' ? undefined : Number(v))} />
          <NumberInput label="Параллельных источников" placeholder="2" min={1} max={8} value={doc.worker?.concurrency ?? ''}
            onChange={(v) => set('worker.concurrency', v === '' ? undefined : Number(v))} />
        </SimpleGrid>
      </Card>
      <Card withBorder>
        <Title order={5}>Темп сбора</Title>
        <Text size="sm" c="dimmed" mb="sm">
          Бережная нагрузка на площадки. При ответах 429/503 пауза автоматически удваивается, после третьего —
          прогон прерывается с ошибкой.
        </Text>
        <SimpleGrid cols={{ base: 1, md: 3 }}>
          <DelayInput value={doc.request_delay} placeholder={[1.5, 4]} onChange={(v) => set('request_delay', v)} />
          <NumberInput label="Макс. новых вакансий за прогон" description="лимит отсекает самые старые" placeholder="300" min={1}
            value={doc.max_items_per_run ?? ''} onChange={(v) => set('max_items_per_run', v === '' ? undefined : Number(v))} />
          <Switch mt="xl" label="Блокировать счётчики аналитики" checked={doc.block_resources ?? false}
            onChange={(e) => set('block_resources', e.currentTarget.checked ? true : undefined)} />
        </SimpleGrid>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Дедупликация</Title>
        <SimpleGrid cols={{ base: 1, md: 2 }}>
          <div>
            <Text size="sm" fw={500}>Порог похожести: {Math.round((doc.dedup?.similarity_threshold ?? 0.6) * 100)}%</Text>
            <Slider mt="xs" min={0.1} max={1} step={0.05} value={doc.dedup?.similarity_threshold ?? 0.6}
              onChange={(v) => set('dedup.similarity_threshold', v)} label={(v) => `${Math.round(v * 100)}%`} />
          </div>
          <NumberInput label="Сколько похожих показывать" placeholder="20" min={1} max={200} value={doc.dedup?.max_candidates ?? ''}
            onChange={(v) => set('dedup.max_candidates', v === '' ? undefined : Number(v))} />
          <AutoLinkSettings dedup={doc.dedup ?? {}} set={set} />
        </SimpleGrid>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Уведомления в Telegram</Title>
        <SimpleGrid cols={{ base: 1, md: 4 }}>
          <Switch label="Включены" checked={!!n.enabled} onChange={(e) => set('notifications.enabled', e.currentTarget.checked)} mt="lg" />
          <TextInput label="chat_id" description="va notify chat-id" value={n.chat_id ?? ''}
            onChange={(e) => {
              const v = e.currentTarget.value.trim()
              set('notifications.chat_id', /^-?\d+$/.test(v) ? Number(v) : v)
            }} />
          <Select label="Когда" value={n.mode ?? 'changes'} onChange={(v) => set('notifications.mode', v)} allowDeselect={false}
            data={[{ value: 'changes', label: 'новые вакансии или ошибки' }, { value: 'always', label: 'после каждого прогона' }, { value: 'errors', label: 'только ошибки' }]} />
          <NumberInput label="Вакансий в сообщении" placeholder="10" min={0} max={50} value={n.max_items ?? ''}
            onChange={(v) => set('notifications.max_items', v === '' ? undefined : Number(v))} />
          <Switch label="Уведомлять о ручных запусках" checked={n.notify_manual_runs ?? true}
            onChange={(e) => set('notifications.notify_manual_runs', e.currentTarget.checked)} />
        </SimpleGrid>
      </Card>
    </Stack>
  )
}

function flattenAreas(areas: Area[], parents: string[] = []): { value: string; label: string }[] {
  return areas.flatMap((a) => [
    { value: a.id, label: [...parents, a.name].join(' › ') },
    ...flattenAreas(a.areas, [...parents, a.name]),
  ])
}

function ParamsEditor({ platform, value, label, onChange }: {
  platform: string
  value: Doc | undefined
  label?: string
  onChange: (params: Doc | undefined) => void
}) {
  const params: Doc = value ?? {}
  const isHh = platform === 'hh'
  const areas = useAreas(isHh)
  const areaOptions = useMemo(() => flattenAreas(areas.data ?? []), [areas.data])
  const { area, ...rest } = params
  const [text, setText] = useState(JSON.stringify(isHh ? rest : params, null, 2))
  const [error, setError] = useState<string | null>(null)

  const commit = (value: string) => {
    try {
      const parsed = value.trim() ? JSON.parse(value) : {}
      setError(null)
      const merged = isHh && area ? { ...parsed, area } : parsed
      onChange(Object.keys(merged).length ? merged : undefined)
    } catch {
      setError('Некорректный JSON')
    }
  }

  return (
    <Stack gap="xs">
      {isHh && (
        <MultiSelect label="Регионы hh" searchable limit={50} placeholder={areas.isPending ? 'загрузка…' : 'Москва, Санкт-Петербург…'}
          data={areaOptions} value={(area ?? []).map(String)}
          onChange={(v) => onChange({ ...params, area: v.length ? v.map(Number) : undefined })} />
      )}
      <JsonInput label={label ?? (isHh ? 'Прочие параметры поиска hh' : 'Параметры поиска площадки')}
        description="Передаются в URL поиска как есть" autosize minRows={2} value={text}
        onChange={setText} onBlur={() => commit(text)} error={error} formatOnBlur />
    </Stack>
  )
}

/** Presets laid over the common params, one search per preset (spec 003 §2). */
function PresetsEditor({ platform, presets, onChange }: {
  platform: string
  presets: Doc[]
  onChange: (presets: Doc[] | undefined) => void
}) {
  // Stable keys: a removed preset must not leave its JSON text in the next one's editor.
  const [keys, setKeys] = useState(() => presets.map((_, i) => i))
  const [nextKey, setNextKey] = useState(presets.length)
  const update = (list: Doc[], nextKeys: number[]) => {
    setKeys(nextKeys)
    onChange(list.length ? list : undefined)
  }
  return (
    <Stack gap="xs">
      <Text size="sm" fw={500}>Пресеты</Text>
      <Text size="xs" c="dimmed">
        Каждый пресет накладывается на общие параметры и даёт отдельный поиск; без пресетов — один поиск по общим.
      </Text>
      {presets.map((preset, i) => (
        <Card key={keys[i]} withBorder p="xs">
          <Group justify="space-between" mb={4}>
            <Text size="sm" c="dimmed">Пресет {i + 1}</Text>
            <ActionIcon color="red" variant="subtle" onClick={() => update(presets.filter((_, j) => j !== i), keys.filter((_, j) => j !== i))}>
              <IconTrash size={14} />
            </ActionIcon>
          </Group>
          <ParamsEditor platform={platform} value={preset} label="Параметры пресета"
            onChange={(p) => update(presets.map((x, j) => (j === i ? p ?? {} : x)), keys)} />
        </Card>
      ))}
      <Group>
        <Button size="xs" variant="light" leftSection={<IconPlus size={14} />}
          onClick={() => (update([...presets, {}], [...keys, nextKey]), setNextKey(nextKey + 1))}>
          Добавить пресет
        </Button>
      </Group>
    </Stack>
  )
}

function SourceCard({ source, onChange, onRemove }: { source: SourceDocument; onChange: (s: SourceDocument) => void; onRemove: () => void }) {
  const set = (key: string, value: unknown) => onChange(setPath(source, [key], value) as SourceDocument)
  const tg = source.platform === 'telegram'
  return (
    <Card withBorder>
      <Group justify="space-between" mb="sm">
        <Group gap="xs">
          <Title order={5}>{(source.name as string) || source.id}</Title>
          <Text size="sm" c="dimmed">{PLATFORM_LABELS[source.platform] ?? source.platform}</Text>
        </Group>
        <Group gap="xs">
          <Switch label="Включён" checked={source.enabled !== false} onChange={(e) => set('enabled', e.currentTarget.checked ? undefined : false)} />
          <ActionIcon color="red" variant="subtle" onClick={onRemove}><IconTrash size={16} /></ActionIcon>
        </Group>
      </Group>
      <SimpleGrid cols={{ base: 1, md: 3 }}>
        <TextInput label="ID" description="латиница, цифры, - и _" value={source.id} onChange={(e) => set('id', e.currentTarget.value)} />
        <TextInput label="Название" value={(source.name as string) ?? ''} onChange={(e) => set('name', e.currentTarget.value)} />
        <TextInput label="Расписание" placeholder="по умолчанию" value={(source.schedule as string) ?? ''} onChange={(e) => set('schedule', e.currentTarget.value)} />
        <TextInput label="Разброс запуска" placeholder="как в «Основное»" value={(source.schedule_jitter as string) ?? ''} onChange={(e) => set('schedule_jitter', e.currentTarget.value)} />
        {tg && (
          <TextInput label="Канал / топик" description="@channel, @forum/1 или ссылка t.me" placeholder="@job_python" style={{ gridColumn: 'span 2' }}
            value={(source.url as string) ?? ''} onChange={(e) => set('url', e.currentTarget.value)} />
        )}
        {tg && <TextInput label="Окно правок" placeholder="3d" value={(source.edit_window as string) ?? ''} onChange={(e) => set('edit_window', e.currentTarget.value)} />}
        <TagsInput label="Свои ключевые слова" description="вместо общих; пусто — общие" value={(source.keywords as string[]) ?? []}
          onChange={(v) => set('keywords', v.length ? v : undefined)} />
        <TagsInput label="Доп. ключевые слова" description="к общим" value={(source.extra_keywords as string[]) ?? []} onChange={(v) => set('extra_keywords', v)} />
        <TagsInput label="Доп. исключения" value={(source.extra_exclude_keywords as string[]) ?? []} onChange={(v) => set('extra_exclude_keywords', v)} />
      </SimpleGrid>
      {!tg && (
        <SimpleGrid cols={{ base: 1, md: 3 }} mt="sm">
          <DelayInput value={source.request_delay as [number, number] | undefined} placeholder={[1.5, 4]}
            onChange={(v) => set('request_delay', v)} />
          <NumberInput label="Макс. новых за прогон" placeholder="как в «Основное»" min={1}
            value={(source.max_items_per_run as number) ?? ''} onChange={(v) => set('max_items_per_run', v === '' ? undefined : Number(v))} />
          <Select label="Блокировать аналитику" value={source.block_resources === undefined ? 'default' : String(source.block_resources)}
            onChange={(v) => set('block_resources', v === 'default' || v === null ? undefined : v === 'true')} allowDeselect={false}
            data={[{ value: 'default', label: 'как в «Основное»' }, { value: 'true', label: 'да' }, { value: 'false', label: 'нет' }]} />
        </SimpleGrid>
      )}
      {!tg && (
        <div style={{ marginTop: 12 }}>
          <ParamsEditor platform={source.platform} value={source.params as Doc | undefined} label={source.platform === 'hh' ? 'Общие прочие параметры hh' : 'Общие параметры поиска'}
            onChange={(p) => set('params', p)} />
          <div style={{ marginTop: 12 }}>
            <PresetsEditor platform={source.platform} presets={(source.param_presets as Doc[]) ?? []}
              onChange={(p) => set('param_presets', p)} />
          </div>
        </div>
      )}
    </Card>
  )
}

function SourcesTab({ doc, setDoc }: { doc: Doc; setDoc: (d: Doc) => void }) {
  const [platform, setPlatform] = useState<string | null>('telegram')
  const sources: SourceDocument[] = doc.sources ?? []
  const update = (list: SourceDocument[]) => setDoc({ ...doc, sources: list })
  const add = () => {
    if (!platform) return
    const id = `${platform === 'telegram' ? 'tg' : platform}-${sources.length + 1}`
    update([...sources, platform === 'telegram' ? { id, platform, url: '' } : { id, platform }])
  }
  return (
    <Stack>
      {sources.map((s, i) => (
        <SourceCard key={i} source={s}
          onChange={(next) => update(sources.map((x, j) => (j === i ? next : x)))}
          onRemove={() =>
            modals.openConfirmModal({
              title: `Удалить источник ${s.id}?`,
              children: <Text size="sm">Источник пропадёт из настроек. Уже собранные вакансии останутся, лента источника будет доступна как выключенная.</Text>,
              labels: { confirm: 'Удалить', cancel: 'Отмена' },
              confirmProps: { color: 'red' },
              onConfirm: () => update(sources.filter((_, j) => j !== i)),
            })
          } />
      ))}
      <Group>
        <Select w={200} value={platform} onChange={setPlatform} allowDeselect={false}
          data={Object.entries(PLATFORM_LABELS).map(([value, label]) => ({ value, label }))} />
        <Button variant="light" leftSection={<IconPlus size={16} />} onClick={add}>Добавить источник</Button>
      </Group>
    </Stack>
  )
}

function YamlTab({ raw, path, version, onReload }: { raw: string; path: string; version: string; onReload: () => void }) {
  const [text, setText] = useState(raw)
  const save = useSaveSettings()
  useEffect(() => setText(raw), [raw])
  return (
    <Stack>
      <Text size="sm" c="dimmed">{path} — комментарии сохраняются. Перед сохранением файл проверяется.</Text>
      <SaveErrors error={save.error} onReload={() => (save.reset(), onReload())} />
      <Card withBorder p={0}>
        <CodeMirror value={text} onChange={setText} extensions={[yaml()]} minHeight="400px" basicSetup={{ foldGutter: false }} />
      </Card>
      <Group>
        <Button leftSection={<IconDeviceFloppy size={16} />} loading={save.isPending} disabled={text === raw}
          onClick={() => save.mutate({ text, version }, { onSuccess: () => notifications.show({ message: 'settings.yaml сохранён' }) })}>
          Сохранить YAML
        </Button>
        {text !== raw && <Button variant="subtle" onClick={() => setText(raw)}>Отменить изменения</Button>}
      </Group>
    </Stack>
  )
}

function ExclusionsTab() {
  const [q, setQ] = useState('')
  const [debouncedQ] = useDebouncedValue(q, 300)
  const [sourceId, setSourceId] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<number[]>([])
  const limit = 50
  const sources = useSources()
  const list = useExclusions({ q: debouncedQ || undefined, source_id: sourceId ?? undefined, offset: (page - 1) * limit, limit })
  const invalidate = useInvalidateVacancies()
  const remove = useMutation({
    mutationFn: (ids: number[]) => api<{ count: number }>('/exclusions/delete', { method: 'POST', json: { ids } }),
    onSuccess: (r) => {
      notifications.show({ message: `Убрано из списка: ${r.count}. Эти вакансии снова соберутся, если они ещё есть на площадке.` })
      setSelected([])
      invalidate()
    },
  })
  const confirm = (ids: number[]) =>
    modals.openConfirmModal({
      title: 'Убрать из списка исключённых?',
      children: <Text size="sm">Вакансий: {ids.length}. При следующем прогоне они могут быть собраны снова (ручные правки не восстановятся).</Text>,
      labels: { confirm: 'Убрать', cancel: 'Отмена' },
      onConfirm: () => remove.mutate(ids),
    })
  const items = list.data?.items ?? []
  const allSelected = items.length > 0 && items.every((i) => selected.includes(i.id))

  return (
    <Stack>
      <Text size="sm" c="dimmed">Удалённые вакансии. Сборщик их пропускает, пока они в этом списке.</Text>
      <Group>
        <TextInput placeholder="Поиск по названию или компании" value={q} onChange={(e) => (setQ(e.currentTarget.value), setPage(1))} w={320} />
        <Select placeholder="Все источники" clearable value={sourceId} onChange={(v) => (setSourceId(v), setPage(1))}
          data={(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))} />
        <Button variant="light" disabled={!selected.length} onClick={() => confirm(selected)} loading={remove.isPending}>
          Убрать выбранные ({selected.length})
        </Button>
      </Group>
      {list.isPending ? <Center><Loader /></Center> : (
        <Card withBorder p={0}>
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={40}>
                  <Checkbox checked={allSelected} indeterminate={!allSelected && selected.length > 0}
                    onChange={() => setSelected(allSelected ? [] : items.map((i) => i.id))} />
                </Table.Th>
                <Table.Th>Вакансия</Table.Th>
                <Table.Th>Источник</Table.Th>
                <Table.Th>Удалена</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {items.map((e) => (
                <Table.Tr key={e.id}>
                  <Table.Td>
                    <Checkbox checked={selected.includes(e.id)}
                      onChange={() => setSelected(selected.includes(e.id) ? selected.filter((x) => x !== e.id) : [...selected, e.id])} />
                  </Table.Td>
                  <Table.Td>
                    {e.url ? <Anchor href={e.url} target="_blank" size="sm">{e.title}</Anchor> : <Text size="sm">{e.title}</Text>}
                    {e.company && <Text size="xs" c="dimmed">{e.company}</Text>}
                  </Table.Td>
                  <Table.Td><Text size="sm">{e.source_id}</Text></Table.Td>
                  <Table.Td><Text size="sm">{formatDate(e.deleted_at)}</Text></Table.Td>
                  <Table.Td><Button size="xs" variant="subtle" onClick={() => confirm([e.id])}>Убрать</Button></Table.Td>
                </Table.Tr>
              ))}
              {!items.length && (
                <Table.Tr><Table.Td colSpan={5}><Text size="sm" c="dimmed" ta="center" py="md">Список пуст</Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Card>
      )}
      {(list.data?.total ?? 0) > limit && (
        <Pagination total={Math.ceil((list.data?.total ?? 0) / limit)} value={page} onChange={setPage} />
      )}
    </Stack>
  )
}

export function SettingsPage() {
  const settings = useSettings()
  const save = useSaveSettings()
  const [doc, setDoc] = useState<Doc | null>(null)
  const [tab, setTab] = useState<string | null>('general')

  useEffect(() => {
    if (settings.data) setDoc(settings.data.document)
  }, [settings.data])

  if (settings.isPending || !doc) return settings.isError ? <SaveErrors error={settings.error} /> : <Center py="xl"><Loader /></Center>
  const dirty = JSON.stringify(doc) !== JSON.stringify(settings.data!.document)
  const reload = async () => {
    save.reset()
    const fresh = await settings.refetch()
    if (fresh.data) setDoc(fresh.data.document)
  }
  const formTab = tab === 'general' || tab === 'sources'

  return (
    <Stack maw={1200}>
      <Group justify="space-between">
        <Title order={3}>Настройки</Title>
        {formTab && (
          <Group>
            {dirty && <Button variant="subtle" onClick={() => setDoc(settings.data!.document)}>Отменить</Button>}
            <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={save.isPending}
              onClick={() => save.mutate({ document: doc as SettingsDocument, version: settings.data!.version }, { onSuccess: () => notifications.show({ message: 'Настройки сохранены в settings.yaml' }) })}>
              Сохранить
            </Button>
          </Group>
        )}
      </Group>
      {formTab && <SaveErrors error={save.error} onReload={reload} />}
      {settings.data!.warnings.length > 0 && (
        <Alert color="yellow" title="Неизвестные ключи в settings.yaml — игнорируются">
          {settings.data!.warnings.map((w) => <Text key={w} size="sm">{w}</Text>)}
        </Alert>
      )}
      <Tabs value={tab} onChange={setTab}>
        <Tabs.List mb="md">
          <Tabs.Tab value="general">Основное</Tabs.Tab>
          <Tabs.Tab value="sources">Источники</Tabs.Tab>
          <Tabs.Tab value="yaml">YAML</Tabs.Tab>
          <Tabs.Tab value="exclusions">Исключённые вакансии</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="general"><GeneralTab doc={doc} setDoc={setDoc} /></Tabs.Panel>
        <Tabs.Panel value="sources"><SourcesTab doc={doc} setDoc={setDoc} /></Tabs.Panel>
        <Tabs.Panel value="yaml">
          <YamlTab raw={settings.data!.raw} path={settings.data!.path} version={settings.data!.version} onReload={reload} />
        </Tabs.Panel>
        <Tabs.Panel value="exclusions"><ExclusionsTab /></Tabs.Panel>
      </Tabs>
    </Stack>
  )
}
