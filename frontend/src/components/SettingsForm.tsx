import {
  ActionIcon,
  Alert,
  Box,
  Button,
  Card,
  Group,
  Input,
  JsonInput,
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
import { IconDeviceFloppy, IconPlus, IconTrash } from '@tabler/icons-react'
import { type ReactNode, useMemo, useState } from 'react'

import type { ApiError } from '../api/client'
import { useAreas } from '../api/hooks'
import type { Area, SourceDocument } from '../api/types'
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
export function DelayInput({ value, onChange, placeholder }: {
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
    <Input.Wrapper label="Пауза между страницами, с">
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

/** A switch in a row of inputs: an empty label line keeps it level with the inputs. */
export function SwitchField(props: SwitchProps) {
  return (
    <Input.Wrapper label={'\u00a0'}>
      <Group h={36}><Switch {...props} /></Group>
    </Input.Wrapper>
  )
}

/** Title with «Сохранить» / «Отменить», pinned under the app header while the page scrolls. */
export function SaveBar({ title, dirty, saving, onSave, onCancel, extra }: {
  title: ReactNode
  dirty?: boolean
  saving?: boolean
  onSave?: () => void
  onCancel?: () => void
  extra?: ReactNode
}) {
  return (
    <Box pos="sticky" top="var(--app-shell-header-height, 0px)" py="xs" bg="var(--mantine-color-body)"
      style={{ zIndex: 10, borderBottom: '1px solid var(--mantine-color-default-border)' }}>
      <Group justify="space-between" wrap="nowrap">
        {title}
        <Group gap="xs" wrap="nowrap">
          {extra}
          {onSave && dirty && <Button variant="subtle" onClick={onCancel}>Отменить</Button>}
          {onSave && (
            <Button leftSection={<IconDeviceFloppy size={16} />} disabled={!dirty} loading={saving} onClick={onSave}>
              Сохранить
            </Button>
          )}
        </Group>
      </Group>
    </Box>
  )
}

/** One source's settings (the card of a source, spec 001 §8.4). */
export function SourceForm({ source, onChange, onRemove }: { source: SourceDocument; onChange: (s: SourceDocument) => void; onRemove: () => void }) {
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
        <TextInput label="Расписание" placeholder="по умолчанию" value={(source.schedule as string) ?? ''} onChange={(e) => set('schedule', e.currentTarget.value)} />
        <TextInput label="Разброс запуска" placeholder="как в настройках" value={(source.schedule_jitter as string) ?? ''} onChange={(e) => set('schedule_jitter', e.currentTarget.value)} />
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
          <NumberInput label="Макс. новых за прогон" placeholder="как в настройках" min={1}
            value={(source.max_items_per_run as number) ?? ''} onChange={(v) => set('max_items_per_run', v === '' ? undefined : Number(v))} />
          <Select label="Блокировать аналитику" value={source.block_resources === undefined ? 'default' : String(source.block_resources)}
            onChange={(v) => set('block_resources', v === 'default' || v === null ? undefined : v === 'true')} allowDeselect={false}
            data={[{ value: 'default', label: 'как в настройках' }, { value: 'true', label: 'да' }, { value: 'false', label: 'нет' }]} />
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
