import { closestCenter, DndContext, PointerSensor, useSensor, useSensors } from '@dnd-kit/core'
import type { DragEndEvent } from '@dnd-kit/core'
import { SortableContext, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  ActionIcon,
  Alert,
  Box,
  Card,
  Checkbox,
  Group,
  MultiSelect,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { IconGripVertical, IconLock, IconTrash } from '@tabler/icons-react'
import { useSavedFilters } from '../api/hooks'
import type { SavedFilter } from '../api/types'
import { type Doc, setPath } from '../lib/settings'
import { QueryStatus } from './QueryStatus'
import { SwitchField } from './SettingsForm'

const EVENTS = [
  { value: 'summary', label: 'Сводка по прогону' },
  { value: 'manual', label: 'Ручные запуски' },
  { value: 'warnings', label: 'Предупреждения' },
  { value: 'errors', label: 'Ошибки' },
]
const EVENT_VALUES = EVENTS.map((e) => e.value)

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

/** Notifications: what to send and the per-set summary of new vacancies (spec 038). */
export function NotificationsTab({ doc, setDoc }: { doc: Doc; setDoc: (d: Doc) => void }) {
  const set = (path: string, value: unknown, keepNull = false) =>
    setDoc(setPath(doc, path.split('.'), value, keepNull))
  const n = doc.notifications ?? {}
  const events: string[] = n.events ?? EVENT_VALUES
  const sets: SetEntry[] = n.sets ?? []
  const saved = useSavedFilters()
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }))
  const items = saved.data ?? []
  const remaining = items.filter((s: SavedFilter) => !sets.some((e) => e.id === s.id))
  const nameOf = (id: number) => items.find((s) => s.id === id)?.name ?? `#${id} — набор удалён`

  const update = (next: SetEntry[]) => set('notifications.sets', next)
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
        <Title order={5} mb="sm">Что присылать</Title>
        <MultiSelect
          label="Что присылать"
          description="Сводка — после каждого прогона, даже без новых вакансий; ручные запуски — разрешение уведомлять о запусках из UI и CLI; предупреждения — частичные сбои и «источник уже выполняется»; ошибки — прогон завершился с ошибкой"
          data={EVENTS}
          value={events}
          onChange={(v) => set('notifications.events', v)}
        />
        {!events.includes('summary') && (
          <Alert color="yellow" mt="sm">
            Без сводки по прогону списки новых вакансий по наборам не отправляются: сводка по фильтрам — её часть.
          </Alert>
        )}
      </Card>

      <Card withBorder>
        <Title order={5} mb="xs">Сводка по наборам фильтров</Title>
        <Checkbox checked={n.dedupe_sets !== false} label="Не дублировать вакансии между наборами"
          description="Вакансия из предыдущего набора не появится в следующих, но число подходящих под набор не уменьшится"
          onChange={(e) => set('notifications.dedupe_sets', e.currentTarget.checked ? undefined : false)} />
        <Text size="xs" c="dimmed" mt="xs">
          После прогона новые вакансии, подошедшие под набор, приходят списком: в каждом — до своего числа,
          по убыванию совпадения навыков. Встроенный набор «Все» идёт последним и не перемещается.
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
                <Text size="xs" c="dimmed">встроенный набор, всегда последний</Text>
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
