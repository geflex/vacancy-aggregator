import { closestCenter, DndContext, PointerSensor, useSensor, useSensors } from '@dnd-kit/core'
import type { DragEndEvent } from '@dnd-kit/core'
import { SortableContext, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  ActionIcon,
  Alert,
  Box,
  Button,
  Card,
  Checkbox,
  Code,
  Group,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { IconGripVertical, IconLock, IconPlayerPlay, IconRefresh, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import {
  useDefaultTemplate,
  useNotificationPreview,
  useNotificationTest,
  useRuns,
  useSavedFilters,
} from '../api/hooks'
import type { SavedFilter } from '../api/types'
import { formatDate } from '../lib/format'
import { TEMPLATE_PRESETS } from '../lib/notificationTemplates'
import { type Doc, setPath } from '../lib/settings'
import { QueryStatus } from './QueryStatus'
import { SwitchField } from './SettingsForm'

type SetEntry = { id: number; max_items?: number }

/** One draggable filter set of the notification summary (spec 038 §6.1). */
function SetRow({ entry, name, missing, onChange, onRemove }: {
  entry: SetEntry
  name: string
  missing: boolean
  onChange: (limit: number) => void
  onRemove: () => void
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: String(entry.id) })
  return (
    <Box
      ref={setNodeRef}
      style={{
        transform: CSS.Transform.toString(transform),
        transition,
        opacity: isDragging ? 0.7 : 1,
        position: 'relative',
        zIndex: isDragging ? 10 : undefined,
      }}
    >
      <Group gap="xs" wrap="nowrap" py={6} style={{ borderBottom: '1px solid var(--mantine-color-default-border)' }}>
        <Box w={18} style={{ display: 'flex', cursor: 'grab', touchAction: 'none', flexShrink: 0 }} {...attributes} {...listeners}>
          <IconGripVertical size={16} color="var(--mantine-color-dimmed)" />
        </Box>
        <Tooltip label={name} disabled={name.length < 40} openDelay={300}>
          <Text size="sm" truncate style={{ flex: 1, minWidth: 0 }} c={missing ? 'dimmed' : undefined}>
            {name}
          </Text>
        </Tooltip>
        <NumberInput size="xs" w={110} min={0} max={50} value={entry.max_items ?? 10} aria-label="Вакансий в сообщении"
          onChange={(v) => onChange(v === '' ? 10 : Number(v))} />
        <Text size="xs" c="dimmed" w={62}>в сообщении</Text>
        <Tooltip label="Убрать набор">
          <ActionIcon size="sm" variant="subtle" color="gray" aria-label={`Убрать набор «${name}»`} onClick={onRemove}>
            <IconTrash size={14} />
          </ActionIcon>
        </Tooltip>
      </Group>
    </Box>
  )
}

/** Notifications: the one template, run and digest messages, per-set summary (spec 039 §7.1). */
export function NotificationsTab({ doc, setDoc }: { doc: Doc; setDoc: (d: Doc) => void }) {
  const set = (path: string, value: unknown, keepNull = false) =>
    setDoc(setPath(doc, path.split('.'), value, keepNull))
  const n = doc.notifications ?? {}
  const sets: SetEntry[] = n.sets ?? []
  const saved = useSavedFilters()
  const runs = useRuns(undefined, false, 20)
  const defaultTemplate = useDefaultTemplate()
  const preview = useNotificationPreview()
  const test = useNotificationTest()
  const [kind, setKind] = useState<'run' | 'digest'>('run')
  const [runId, setRunId] = useState<string>('synthetic')
  const [result, setResult] = useState<{ text?: string | null; error?: string | null; sent?: boolean; empty?: boolean } | null>(null)
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }))
  const items = saved.data ?? []
  const remaining = items.filter((s: SavedFilter) => !sets.some((e) => e.id === s.id))
  const nameOf = (id: number) => items.find((s) => s.id === id)?.name ?? `#${id} — набор удалён`

  const template: string = n.template ?? defaultTemplate.data?.template ?? ''
  const update = (next: SetEntry[]) => set('notifications.sets', next)
  const body = () => ({
    template,
    kind,
    run_id: kind === 'run' && runId !== 'synthetic' ? Number(runId) : null,
  })
  const runOptions = [
    { value: 'synthetic', label: 'Синтетические данные' },
    ...(runs.data ?? []).map((r) => ({
      value: String(r.id),
      label: `${formatDate(r.started_at ?? r.requested_at)} — ${r.source_id}`,
    })),
  ]
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return
    const from = sets.findIndex((s) => String(s.id) === String(active.id))
    const to = sets.findIndex((s) => String(s.id) === String(over.id))
    if (from < 0 || to < 0) return
    const next = [...sets]
    next.splice(to, 0, ...next.splice(from, 1))
    update(next)
  }

  return (
    <Stack>
      <Card withBorder>
        <Title order={5} mb="sm">Telegram</Title>
        <SimpleGrid cols={{ base: 1, md: 2 }}>
          <SwitchField label="Включены" checked={!!n.enabled} onChange={(e) => set('notifications.enabled', e.currentTarget.checked)} />
          <TextInput label="chat_id" description="личный чат с ботом или группа; узнать — va notify chat-id" value={n.chat_id ?? ''}
            onChange={(e) => {
              const v = e.currentTarget.value.trim()
              set('notifications.chat_id', /^-?\d+$/.test(v) ? Number(v) : v)
            }} />
        </SimpleGrid>
      </Card>

      <Card withBorder>
        <Title order={5} mb="xs">Шаблон</Title>
        <Text size="xs" c="dimmed" mb="sm">
          Один Jinja-шаблон для сообщений о прогонах и дайджеста. Пустой шаблон или шаблон без
          видимого текста — ничего не отправляется.
          {' '}Доступные переменные: <Code>runs</Code>, <Code>new_sets</Code>, <Code>updated</Code>,{' '}
          <Code>returned</Code>, <Code>not_in_sets</Code>, <Code>totals</Code>, <Code>warnings</Code>,{' '}
          <Code>errors</Code>, <Code>period_start</Code>, <Code>period_end</Code>. Фильтры:{' '}
          <Code>limit(n)</Code>, <Code>sort_by('published_at', reverse=True)</Code>, <Code>fmt_dt</Code>.
        </Text>
        <Textarea
          value={template}
          onChange={(e) => set('notifications.template', e.currentTarget.value)}
          autosize minRows={8} maxRows={24} ff="monospace" size="xs"
          aria-label="Шаблон сообщения"
        />
        <Group mt="sm" gap="xs">
          <Select
            size="xs" w={230} placeholder="Готовый шаблон"
            data={TEMPLATE_PRESETS.map((p) => p.label)}
            value={null}
            onChange={(label) => {
              const preset = TEMPLATE_PRESETS.find((p) => p.label === label)
              if (preset) set('notifications.template', preset.template)
            }}
          />
          <Button size="xs" variant="default" leftSection={<IconRefresh size={14} />}
            disabled={!defaultTemplate.data}
            onClick={() => defaultTemplate.data && set('notifications.template', defaultTemplate.data.template)}>
            Сбросить к шаблону по умолчанию
          </Button>
        </Group>

        <Group mt="md" gap="xs" align="flex-end">
          <SegmentedControl size="xs" value={kind} onChange={(v) => setKind(v as 'run' | 'digest')}
            data={[{ value: 'run', label: 'Прогон' }, { value: 'digest', label: 'Дайджест' }]} />
          <Select
            size="xs" w={280} label="Данные для предпросмотра"
            data={runOptions} value={runId} onChange={(v) => setRunId(v ?? 'synthetic')}
            disabled={kind === 'digest'}
            description={kind === 'digest' ? 'для дайджеста — только синтетика' : undefined}
          />
          <Button size="xs" variant="default" leftSection={<IconPlayerPlay size={14} />}
            loading={preview.isPending}
            onClick={() => preview.mutate(body(), { onSuccess: setResult })}>
            Предпросмотр
          </Button>
          <Button size="xs" loading={test.isPending}
            onClick={() => test.mutate(body(), { onSuccess: setResult })}>
            Отправить тест
          </Button>
        </Group>

        {result?.error && <Alert color="red" mt="sm" title="Ошибка шаблона">{result.error}</Alert>}
        {result?.empty && <Alert color="yellow" mt="sm">Пустой рендер: сообщение не отправляется.</Alert>}
        {result?.sent && <Alert color="green" mt="sm">Тестовое сообщение отправлено.</Alert>}
        {result?.text !== undefined && result?.text !== null && (
          <Box mt="sm" p="sm" style={{ border: '1px solid var(--mantine-color-default-border)', borderRadius: 'var(--mantine-radius-sm)' }}>
            <Text size="xs" c="dimmed" mb={4}>Предпросмотр</Text>
            <Box component="pre" style={{ margin: 0, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontFamily: 'var(--mantine-font-family-monospace)', fontSize: 'var(--mantine-font-size-xs)' }}>
              {result.text}
            </Box>
          </Box>
        )}
      </Card>

      <Card withBorder>
        <Title order={5} mb="sm">Прогоны</Title>
        <Stack gap="xs">
          <Switch label="Отправлять сообщение после прогона" description="Одно сообщение на батч; пустой рендер не отправляется"
            checked={n.run?.enabled !== false}
            onChange={(e) => set('notifications.run.enabled', e.currentTarget.checked)} />
          <Switch label="Ручные запуски и CLI" description="Если выключено, батч, где все источники запущены вручную или из CLI, молчит; плановый — нет"
            checked={n.run?.manual !== false}
            onChange={(e) => set('notifications.run.manual', e.currentTarget.checked)} />
        </Stack>
      </Card>

      <Card withBorder>
        <Title order={5} mb="sm">Дайджест</Title>
        <Switch label="Отправлять дайджест по расписанию" description="Одно сообщение по всей ленте за период с прошлой отправки; не зависит от сообщений о прогонах"
          checked={!!n.digest?.enabled}
          onChange={(e) => set('notifications.digest.enabled', e.currentTarget.checked)} />
        <TextInput mt="sm" label="Расписание" description="Интервал (1d, 12h) или cron (0 9 * * *), UTC"
          placeholder="0 9 * * *" value={n.digest?.schedule ?? ''}
          onChange={(e) => set('notifications.digest.schedule', e.currentTarget.value.trim())} />
      </Card>

      <Card withBorder>
        <Title order={5} mb="xs">Сводка по наборам фильтров</Title>
        <Checkbox checked={n.dedupe_sets !== false} label="Не дублировать вакансии между наборами"
          description="Вакансия из предыдущего набора не появится в следующих, но число подходящих под набор не уменьшится"
          onChange={(e) => set('notifications.dedupe_sets', e.currentTarget.checked ? undefined : false)} />
        <Text size="xs" c="dimmed" mt="xs">
          Новые вакансии, подошедшие под набор, попадают в шаблон как блок набора: «Вакансий в сообщении» —
          лимит по умолчанию для шаблона; 0 — набор не выводится. Встроенный набор «Все» идёт последним.
        </Text>
        {saved.data === undefined ? <QueryStatus query={saved} /> : (
          <Stack gap={0} mt="sm">
            <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
              <SortableContext items={sets.map((s) => String(s.id))} strategy={verticalListSortingStrategy}>
                {sets.map((entry, i) => (
                  <SetRow key={entry.id} entry={entry} name={nameOf(entry.id)} missing={!items.some((s) => s.id === entry.id)}
                    onChange={(limit) => update(sets.map((s, j) => (j === i ? { ...s, max_items: limit } : s)))}
                    onRemove={() => update(sets.filter((s) => s.id !== entry.id))} />
                ))}
              </SortableContext>
            </DndContext>
            <Group gap="xs" wrap="nowrap" py={8}>
              <Box w={18} style={{ display: 'flex' }}><IconLock size={15} color="var(--mantine-color-dimmed)" /></Box>
              <Box style={{ flex: 1, minWidth: 0 }}>
                <Text size="sm">Все</Text>
                <Text size="xs" c="dimmed">встроенный набор, всегда последний; 0 — не выводится</Text>
              </Box>
              <NumberInput size="xs" w={110} min={0} max={50} value={n.all_max_items ?? 10} aria-label="Вакансий в сообщении для набора «Все»"
                onChange={(v) => set('notifications.all_max_items', v === '' ? 10 : Number(v))} />
              <Text size="xs" c="dimmed" w={62}>в сообщении</Text>
              <Box w={22} />
            </Group>
          </Stack>
        )}
        <Select mt="sm" size="xs" w={320} placeholder={remaining.length ? 'Добавить набор' : 'Все сохранённые наборы добавлены'}
          disabled={!remaining.length} value={null} data={remaining.map((s) => ({ value: String(s.id), label: s.name }))}
          onChange={(v) => {
            const id = Number(v)
            const item = items.find((s) => s.id === id)
            if (item) update([...sets, { id, max_items: 10 }])
          }} />
        {saved.data?.length === 0 && (
          <Text size="xs" c="dimmed" mt="xs">Сохранённых наборов нет — сохраните набор в фильтрах ленты.</Text>
        )}
      </Card>
    </Stack>
  )
}
