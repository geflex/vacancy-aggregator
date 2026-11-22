import {
  ActionIcon,
  Alert,
  Box,
  type BoxProps,
  Button,
  Card,
  Group,
  Input,
  MultiSelect,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  type SwitchProps,
  TagsInput,
  Text,
  TextInput,
  Title,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconDeviceFloppy, IconPlus, IconTrash } from '@tabler/icons-react'
import { type ReactNode, useMemo, useState } from 'react'

import { type ApiError, api, toQuery } from '../api/client'
import { useAreas } from '../api/hooks'
import type { Area, SettingsOut, SourceDocument } from '../api/types'
import { HelpLabel } from './HelpLabel'
import { ItemAccordion } from './ItemAccordion'
import { PLATFORM_LABELS } from '../lib/format'
import { type Doc, setPath } from '../lib/settings'

// Settings form pieces shared by the settings page and the source card (spec 001 §8.4, §8.5).

export function SaveErrors({ error, onReload }: { error: unknown; onReload?: () => void }) {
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
export function DelayInput({ value, onChange, placeholder, description }: {
  value: [number, number] | undefined
  onChange: (v: [number, number] | undefined) => void
  placeholder: [number, number]
  description?: string
}) {
  const [low, high] = value ?? [undefined, undefined]
  const update = (i: 0 | 1, v: string | number) => {
    const next: (number | undefined)[] = [low, high]
    next[i] = v === '' ? undefined : Number(v)
    if (next[0] === undefined && next[1] === undefined) onChange(undefined)
    else onChange([next[0] ?? next[1]!, next[1] ?? next[0]!])
  }
  return (
    <Input.Wrapper label="Пауза между страницами, с" description={description}>
      <Group grow gap="xs" wrap="nowrap">
        <NumberInput leftSection="от" min={0} max={300} step={0.5} decimalScale={1}
          placeholder={String(placeholder[0])} value={low ?? ''} onChange={(v) => update(0, v)} />
        <NumberInput leftSection="до" min={0} max={300} step={0.5} decimalScale={1}
          placeholder={String(placeholder[1])} value={high ?? ''} onChange={(v) => update(1, v)} />
      </Group>
    </Input.Wrapper>
  )
}

function flattenAreas(areas: Area[], parents: string[] = []): { value: string; label: string }[] {
  return areas.flatMap((a) => [
    { value: a.id, label: [...parents, a.name].join(' › ') },
    ...flattenAreas(a.areas, [...parents, a.name]),
  ])
}

type ParamValue = string | number | boolean
interface ParamRow { id: number; key: string; values: ParamValue[]; list: boolean }

const showValue = (v: unknown) => (typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v))

function toRows(doc: Doc, firstId = 0): ParamRow[] {
  return Object.entries(doc).map(([key, v], i) => ({
    id: firstId + i,
    key,
    values: v === null || v === undefined ? [] : Array.isArray(v) ? v : [v as ParamValue],
    list: Array.isArray(v),
  }))
}

/** One value -> a scalar (unless it was a list), several -> a list; rows without a key or values are dropped. */
function fromRows(rows: ParamRow[]): Doc {
  const doc: Doc = {}
  for (const r of rows) {
    if (r.key.trim() && r.values.length) doc[r.key.trim()] = r.values.length > 1 || r.list ? r.values : r.values[0]
  }
  return doc
}

// How the connector puts several values of a key into the search URL.
const MULTI_VALUE_HELP: Record<string, string> = {
  hh: 'несколько значений — ключ повторяется в URL',
  talanto: 'несколько значений — ключ повторяется в URL',
  hirify: 'несколько значений — через запятую в одном параметре',
  rvc: 'несколько значений — через запятую в одном параметре',
  habr: 'несколько значений — ключ повторяется в URL',
  geekjob: 'фильтры работают только вместе с поиском qs; без qs — весь список площадки',
  getmatch: 'несколько значений — ключ повторяется в URL',
  hirehi: 'профессия задаёт страницу каталога (/vacancies/python); текстового поиска нет',
}

/** Search params as «key — values» rows (spec 001 §8.5): the URL has no nesting, a key may repeat. */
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
  const [rows, setRows] = useState(() => toRows(isHh ? rest : params))
  const [nextId, setNextId] = useState(rows.length)
  const [url, setUrl] = useState('')
  const [urlError, setUrlError] = useState<string | null>(null)
  const [parsing, setParsing] = useState(false)

  const emit = (doc: Doc) => onChange(Object.keys(doc).length ? doc : undefined)
  const update = (next: ParamRow[]) => {
    setRows(next)
    emit({ ...fromRows(next), ...(isHh && area ? { area } : {}) })
  }
  const setRow = (id: number, patch: Partial<ParamRow>) => update(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)))
  // Values not edited keep their YAML type (numbers, booleans).
  const setValues = (row: ParamRow, texts: string[]) =>
    setRow(row.id, { values: texts.map((t) => row.values.find((v) => showValue(v) === t) ?? t) })

  const replace = (parsed: Doc) => {
    const { area: parsedArea, ...other } = parsed
    const next = toRows(isHh ? other : parsed, nextId)
    setNextId(nextId + next.length)
    setRows(next)
    setUrl('')
    emit({ ...fromRows(next), ...(isHh && parsedArea ? { area: parsedArea } : {}) })
  }
  const parseUrl = async () => {
    setParsing(true)
    try {
      const parsed = await api<Doc>(`/search-url/params${toQuery({ platform, url })}`)
      setUrlError(null)
      if (!Object.keys(params).length) return replace(parsed)
      modals.openConfirmModal({
        title: 'Заменить параметры?',
        children: (
          <Stack gap={4}>
            <Text size="sm">Текущие параметры заменятся разобранными из ссылки:</Text>
            {Object.entries(parsed).map(([k, v]) => (
              <Text key={k} size="sm" ff="monospace">{k} = {Array.isArray(v) ? v.map(showValue).join(' | ') : showValue(v)}</Text>
            ))}
          </Stack>
        ),
        labels: { confirm: 'Заменить', cancel: 'Отмена' },
        onConfirm: () => replace(parsed),
      })
    } catch (e) {
      setUrlError((e as ApiError).message)
    } finally {
      setParsing(false)
    }
  }

  return (
    <Stack gap="xs">
      {isHh && (
        <MultiSelect label="Регионы hh" searchable limit={50} placeholder={areas.isPending ? 'загрузка…' : 'Москва, Санкт-Петербург…'}
          data={areaOptions} value={(area ?? []).map(String)}
          onChange={(v) => onChange({ ...params, area: v.length ? v.map(Number) : undefined })} />
      )}
      <Input.Wrapper label={label ?? (isHh ? 'Прочие параметры поиска hh' : 'Параметры поиска площадки')}
        description={`Передаются в URL поиска как есть; ${MULTI_VALUE_HELP[platform] ?? 'несколько значений — ключ повторяется'}`}>
        <Stack gap={6} mt={6}>
          {rows.map((r) => (
            <Group key={r.id} gap="xs" wrap="nowrap" align="start">
              <TextInput w={200} placeholder="ключ" value={r.key} onChange={(e) => setRow(r.id, { key: e.currentTarget.value })} />
              <TagsInput flex={1} placeholder="значение, Enter — ещё одно" splitChars={[]} value={r.values.map(showValue)}
                onChange={(texts) => setValues(r, texts)} />
              <ActionIcon mt={6} color="red" variant="subtle" onClick={() => update(rows.filter((x) => x.id !== r.id))}>
                <IconTrash size={14} />
              </ActionIcon>
            </Group>
          ))}
          <Group gap="xs" wrap="nowrap" align="start">
            <Button size="xs" mt={4} variant="light" leftSection={<IconPlus size={14} />}
              onClick={() => (setRows([...rows, { id: nextId, key: '', values: [], list: false }]), setNextId(nextId + 1))}>
              Параметр
            </Button>
            <TextInput flex={1} size="xs" placeholder="Вставить URL выдачи площадки — параметры разберутся из него"
              value={url} error={urlError} onChange={(e) => (setUrl(e.currentTarget.value), setUrlError(null))}
              onKeyDown={(e) => e.key === 'Enter' && url.trim() && parseUrl()} />
            <Button size="xs" variant="default" disabled={!url.trim()} loading={parsing} onClick={parseUrl}>Разобрать</Button>
          </Group>
        </Stack>
      </Input.Wrapper>
    </Stack>
  )
}

/** Presets laid over the common params, one search per preset (spec 003 §2). */
function PresetsEditor({ platform, presets, onChange }: {
  platform: string
  presets: Doc[]
  onChange: (presets: Doc[] | undefined) => void
}) {
  // Stable keys: a removed preset must not leave its rows in the next one's editor.
  const [keys, setKeys] = useState(() => presets.map((_, i) => i))
  const [nextKey, setNextKey] = useState(presets.length)
  // One preset at a time is open; a new one is open at once (spec 001 §8.0).
  const [open, setOpen] = useState<string | null>(null)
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
      <ItemAccordion items={presets} keyOf={(_, i) => String(keys[i])} value={open} onChange={setOpen}
        title={(_, i) => `Пресет ${i + 1}`}
        summary={(preset) => Object.entries(preset).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : String(v)}`).join(' · ')
          || 'без своих параметров'}
        actions={(_, i) => (
          <ActionIcon color="red" variant="subtle" title="Удалить" onClick={() => update(presets.filter((_, j) => j !== i), keys.filter((_, j) => j !== i))}>
            <IconTrash size={14} />
          </ActionIcon>
        )}>
        {(preset, i) => (
          <ParamsEditor platform={platform} value={preset} label="Параметры пресета"
            onChange={(p) => update(presets.map((x, j) => (j === i ? p ?? {} : x)), keys)} />
        )}
      </ItemAccordion>
      <Group>
        <Button size="xs" variant="light" leftSection={<IconPlus size={14} />}
          onClick={() => (update([...presets, {}], [...keys, nextKey]), setOpen(String(nextKey)), setNextKey(nextKey + 1))}>
          Добавить пресет
        </Button>
      </Group>
    </Stack>
  )
}

/** A switch in a row of inputs: an empty label line keeps it level with the inputs. */
export function SwitchField(props: SwitchProps) {
  return (
    <Input.Wrapper label={'\u00a0'}>
      <Group h={36}><Switch {...props} /></Group>
    </Input.Wrapper>
  )
}

/** Pinned under the app header while the page scrolls. */
export function Sticky({ children, style, ...props }: BoxProps & { children: ReactNode }) {
  return (
    <Box pos="sticky" top="var(--sticky-top, var(--app-shell-header-height, 0px))" bg="var(--mantine-color-body)" style={{ zIndex: 10, ...style as object }} {...props}>
      {children}
    </Box>
  )
}

/** «Отменить» (only with changes) and «Сохранить». */
export function SaveButtons({ dirty, saving, onSave, onCancel }: {
  dirty: boolean
  saving?: boolean
  onSave: () => void
  onCancel: () => void
}) {
  return (
    <Group gap="xs" wrap="nowrap">
      {dirty && <Button variant="subtle" onClick={onCancel}>Отменить</Button>}
      <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={saving} onClick={onSave}>
        Сохранить
      </Button>
    </Group>
  )
}

const EDIT_WINDOW_HELP = 'На сколько назад каждый прогон перечитывает уже известные посты, чтобы подхватить правки. '
  + 'Посты старше окна и старше последнего собранного не читаются, даже если вакансия удалена с «Не исключать» '
  + 'или порог «Не собирать вакансии старше» больше. Чтобы собрать старые посты заново, временно увеличьте окно и этот порог.'

const WEB_EDIT_WINDOW_HELP = 'Известные вакансии моложе окна прогон открывает заново, чтобы увидеть правки работодателя '
  + '(история на площадке, спека 028). Каждая открытая страница — несколько секунд и лишний заход на площадку. '
  + '0 — не перепроверять.'
const RECHECK_HELP = 'Одну вакансию из окна правок прогон открывает не чаще раза в этот интервал. '
  + 'Раньше — только если в выдаче поменялся её заголовок. Так же часто открываются скрытые вакансии '
  + 'с причинами скрытия — и вне окна правок (спека 029).'
const TG_RECHECK_HELP = 'Скрытые посты с причинами скрытия прогон перечитывает не чаще раза в этот интервал, '
  + 'и вне окна правок: вдруг работодатель изменил условия (спека 029).'

/** A placeholder of an empty field: the value it inherits (spec 001 §8.4). */
const inherited = (value: unknown) => `${value ?? 'нет'} (как в настройках)`

/** One source's settings (the card of a source, spec 001 §8.4); `defaults`: the saved global settings. */
export function SourceForm({ source, defaults, onChange, onRemove }: {
  source: SourceDocument
  defaults: SettingsOut['effective']
  onChange: (s: SourceDocument) => void
  onRemove: () => void
}) {
  const set = (key: string, value: unknown) => onChange(setPath(source, [key], value) as SourceDocument)
  const tg = source.platform === 'telegram'
  return (
    <Card withBorder>
      <Group justify="space-between" mb="sm">
        <Title order={5}>Настройки · {PLATFORM_LABELS[source.platform] ?? source.platform}</Title>
        <Group gap="xs">
          <Switch label="Включён" checked={source.enabled !== false} onChange={(e) => set('enabled', e.currentTarget.checked ? undefined : false)} />
          <Button size="xs" color="red" variant="subtle" leftSection={<IconTrash size={14} />} onClick={onRemove}>Удалить</Button>
        </Group>
      </Group>
      <SimpleGrid cols={{ base: 1, md: 3 }}>
        <TextInput label="ID" description="латиница, цифры, - и _" value={source.id} onChange={(e) => set('id', e.currentTarget.value)} />
        <TextInput label="Название" value={(source.name as string) ?? ''} onChange={(e) => set('name', e.currentTarget.value)} />
        <TextInput label="Расписание" placeholder={inherited(defaults.default_schedule)} value={(source.schedule as string) ?? ''} onChange={(e) => set('schedule', e.currentTarget.value)} />
        <TextInput label="Разброс запуска" placeholder={inherited(defaults.schedule_jitter)} value={(source.schedule_jitter as string) ?? ''} onChange={(e) => set('schedule_jitter', e.currentTarget.value)} />
        <TextInput label="Не собирать вакансии старше" placeholder={inherited(defaults.max_age)} value={(source.max_age as string) ?? ''} onChange={(e) => set('max_age', e.currentTarget.value)} />
        <TextInput label={<HelpLabel label="Окно правок" help={tg ? EDIT_WINDOW_HELP : WEB_EDIT_WINDOW_HELP} />} placeholder="3d (по умолчанию)" value={(source.edit_window as string) ?? ''} onChange={(e) => set('edit_window', e.currentTarget.value)} />
        <TextInput label={<HelpLabel label="Интервал перепроверки" help={tg ? TG_RECHECK_HELP : RECHECK_HELP} />} placeholder="1d (по умолчанию)" value={(source.recheck_interval as string) ?? ''} onChange={(e) => set('recheck_interval', e.currentTarget.value)} />
        {tg && (
          <TextInput label="Канал / топик" description="@channel, @forum/1 или ссылка t.me" placeholder="@job_python" style={{ gridColumn: 'span 2' }}
            value={(source.url as string) ?? ''} onChange={(e) => set('url', e.currentTarget.value)} />
        )}
        {tg && (
          <MultiSelect label="Данные по ссылкам на" description="пост со ссылкой на одну вакансию площадки берёт её данные"
            placeholder="не переходить" data={(['hh', 'talanto', 'hirify', 'rvc', 'habr', 'geekjob', 'getmatch', 'hirehi', 'telegraph'] as const).map((p) => ({ value: p, label: PLATFORM_LABELS[p] }))}
            value={(source.follow_links as string[]) ?? []} onChange={(v) => set('follow_links', v.length ? v : undefined)} />
        )}
        <TagsInput label="Свои ключевые слова" description="вместо общих; пусто — общие" value={(source.keywords as string[]) ?? []}
          onChange={(v) => set('keywords', v.length ? v : undefined)} />
        <TagsInput label="Доп. ключевые слова" description="к общим" value={(source.extra_keywords as string[]) ?? []} onChange={(v) => set('extra_keywords', v)} />
        <TagsInput label="Доп. исключения" value={(source.extra_exclude_keywords as string[]) ?? []} onChange={(v) => set('extra_exclude_keywords', v)} />
      </SimpleGrid>
      {!tg && (
        <SimpleGrid cols={{ base: 1, md: 3 }} mt="sm">
          <DelayInput value={source.request_delay as [number, number] | undefined} placeholder={defaults.request_delay} description="пусто — как в настройках"
            onChange={(v) => set('request_delay', v)} />
          <NumberInput label="Макс. новых за прогон" placeholder={inherited(defaults.max_items_per_run)} min={1}
            value={(source.max_items_per_run as number) ?? ''} onChange={(v) => set('max_items_per_run', v === '' ? undefined : Number(v))} />
          <Select label="Блокировать аналитику" value={source.block_resources === undefined ? 'default' : String(source.block_resources)}
            onChange={(v) => set('block_resources', v === 'default' || v === null ? undefined : v === 'true')} allowDeselect={false}
            data={[{ value: 'default', label: inherited(defaults.block_resources ? 'да' : 'нет') }, { value: 'true', label: 'да' }, { value: 'false', label: 'нет' }]} />
        </SimpleGrid>
      )}
      {!tg && (
        <Stack gap="sm" mt="sm">
          <ParamsEditor platform={source.platform} value={source.params as Doc | undefined} label={source.platform === 'hh' ? 'Общие прочие параметры hh' : 'Общие параметры поиска'}
            onChange={(p) => set('params', p)} />
          <PresetsEditor platform={source.platform} presets={(source.param_presets as Doc[]) ?? []}
            onChange={(p) => set('param_presets', p)} />
        </Stack>
      )}
    </Card>
  )
}
