import { Anchor, Badge, Card, Group, MultiSelect, Paper, ScrollArea, Select, Stack, Switch, Text, TextInput, Title } from '@mantine/core'
import { DndContext, PointerSensor, useDraggable, useDroppable, useSensor, useSensors } from '@dnd-kit/core'
import type { DragEndEvent } from '@dnd-kit/core'
import { IconSearch } from '@tabler/icons-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { useBoard, useSources } from '../api/hooks'
import type { BoardItem } from '../api/types'
import { ChangeModal, type ChangeRequest } from '../components/Application'
import { OUTCOME_COLORS, priorityColor, useLabels } from '../lib/applications'
import { formatSalary, fromNow } from '../lib/format'

const OUTCOME_COLUMN = 'outcome'

function BoardCard({ item }: { item: BoardItem }) {
  const labels = useLabels()
  const v = item.vacancy
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({ id: v.id })
  const style = transform ? { transform: `translate(${transform.x}px, ${transform.y}px)`, zIndex: 10 } : undefined
  const salary = formatSalary(v.metadata)
  return (
    <Card ref={setNodeRef} withBorder padding="xs" style={{ ...style, cursor: 'grab', opacity: isDragging ? 0.8 : 1 }} {...listeners} {...attributes}>
      <Stack gap={4}>
        <Anchor component={Link} to={`/vacancies/${v.id}`} size="sm" fw={600} lineClamp={2}>{v.title}</Anchor>
        <Text size="xs" c="dimmed" lineClamp={1}>
          {[v.metadata.company as string | undefined, salary, v.source_name].filter(Boolean).join(' · ')}
        </Text>
        <Group gap={4}>
          {v.priority != null && <Badge size="xs" variant="light" color={priorityColor(v.priority)}>{labels.priority(v.priority)}</Badge>}
          {v.outcome && <Badge size="xs" variant="outline" color={OUTCOME_COLORS[v.outcome] ?? 'gray'}>{labels.outcome(v.outcome)}</Badge>}
        </Group>
        <Text size="xs" c="dimmed">отклик {fromNow(item.applied_at)} · изменено {fromNow(item.last_event_at)}</Text>
      </Stack>
    </Card>
  )
}

function Column({ id, title, items }: { id: string; title: string; items: BoardItem[] }) {
  const { setNodeRef, isOver } = useDroppable({ id })
  return (
    <Paper ref={setNodeRef} withBorder p="xs" w={260} miw={260} bg={isOver ? 'var(--mantine-color-default-hover)' : undefined}>
      <Group justify="space-between" mb="xs">
        <Text fw={600} size="sm">{title}</Text>
        <Badge size="sm" variant="light" color="gray">{items.length}</Badge>
      </Group>
      <Stack gap="xs" mih={80}>
        {items.map((item) => <BoardCard key={item.vacancy.id} item={item} />)}
      </Stack>
    </Paper>
  )
}

/** Applications by stage; dropping a card on a column changes the stage (spec 002 §4.3). */
export function BoardPage() {
  const labels = useLabels()
  const sources = useSources()
  const [sourceId, setSourceId] = useState<string | null>(null)
  const [priority, setPriority] = useState<string[]>([])
  const [q, setQ] = useState('')
  const [outcomesInStages, setOutcomesInStages] = useState(false)
  const board = useBoard({ source_id: sourceId ?? undefined, priority: priority.map(Number), q: q.trim() || undefined })
  // A dropped card stays in the target column while the comment dialog is open; cancel moves it back.
  const [pending, setPending] = useState<{ item: BoardItem; column: string; request: ChangeRequest } | null>(null)
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))

  const stages = labels.catalog?.stages ?? []
  const columnOf = (item: BoardItem): string => {
    if (pending?.item.vacancy.id === item.vacancy.id) return pending.column
    if (item.vacancy.outcome && !outcomesInStages) return OUTCOME_COLUMN
    return item.vacancy.stage ?? 'applied'
  }
  const items = board.data ?? []
  const inColumn = (id: string) => items.filter((i) => columnOf(i) === id)

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    const item = items.find((i) => i.vacancy.id === active.id)
    if (!item || !over || over.id === columnOf(item)) return
    const column = String(over.id)
    const request: ChangeRequest = column === OUTCOME_COLUMN ? { kind: 'outcome' } : { kind: 'stage', value: column }
    if (request.kind === 'stage' && request.value === item.vacancy.stage) {
      if (!outcomesInStages && item.vacancy.outcome) setOutcomesInStages(true) // just show it there
      return
    }
    setPending({ item, column, request })
  }

  return (
    <Stack>
      <Title order={3}>Отклики</Title>
      <Group gap="sm" align="end">
        <TextInput placeholder="Заголовок или компания" leftSection={<IconSearch size={16} />} value={q} onChange={(e) => setQ(e.currentTarget.value)} />
        <Select placeholder="Все источники" clearable value={sourceId} onChange={setSourceId}
          data={(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))} />
        <MultiSelect placeholder="Приоритет" value={priority} onChange={setPriority}
          data={(labels.catalog?.priorities ?? []).map((p) => ({ value: String(p.value), label: p.label }))} />
        <Switch label="Вакансии с итогом — в колонках этапов" checked={outcomesInStages} onChange={(e) => setOutcomesInStages(e.currentTarget.checked)} />
      </Group>
      {board.data?.length === 0 && <Text c="dimmed">Откликов пока нет — нажмите «Откликнуться» в карточке вакансии.</Text>}
      <DndContext sensors={sensors} onDragEnd={onDragEnd}>
        <ScrollArea type="auto" offsetScrollbars>
          <Group align="start" wrap="nowrap" gap="sm">
            {stages.map((s) => <Column key={s.value} id={s.value} title={s.label} items={inColumn(s.value)} />)}
            {!outcomesInStages && <Column id={OUTCOME_COLUMN} title="Итог" items={inColumn(OUTCOME_COLUMN)} />}
          </Group>
        </ScrollArea>
      </DndContext>
      {pending && (
        <ChangeModal
          vacancyId={pending.item.vacancy.id}
          current={{ stage: pending.item.vacancy.stage ?? 'applied', outcome: pending.item.vacancy.outcome }}
          request={pending.request}
          onClose={() => setPending(null)}
        />
      )}
    </Stack>
  )
}
