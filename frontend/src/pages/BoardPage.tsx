import { Anchor, Badge, Card, Group, MultiSelect, Paper, Select, Stack, Switch, Text, TextInput } from '@mantine/core'
import { DndContext, DragOverlay, PointerSensor, useDraggable, useDroppable, useSensor, useSensors } from '@dnd-kit/core'
import type { DragEndEvent, UniqueIdentifier } from '@dnd-kit/core'
import { IconSearch } from '@tabler/icons-react'
import { useState } from 'react'
import { CompanyApplicationsBadge } from '../components/Company'
import { Link } from 'react-router'

import { notifications } from '@mantine/notifications'

import { useBoard, useBoardCandidates, useSources } from '../api/hooks'
import type { BoardItem, VacancyItem } from '../api/types'
import { ApplyModal, ChangeModal, type ChangeRequest } from '../components/Application'
import { PageHeader } from '../components/PageHeader'
import { SplitView } from '../components/SplitView'
import { OUTCOME_COLORS, priorityColor, useLabels } from '../lib/applications'
import { formatSalary, fromNow } from '../lib/format'

const OUTCOME_COLUMN = 'outcome'
const CANDIDATES_COLUMN = 'candidates'

function BoardCard({ v, applied }: { v: VacancyItem; applied?: BoardItem }) {
  // The card itself stays in place while dragged: the overlay above the columns moves (spec 011 §5).
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({ id: v.id })
  return (
    <div ref={setNodeRef} style={{ cursor: 'grab', opacity: isDragging ? 0.4 : 1 }} {...listeners} {...attributes}>
      <CardBody v={v} applied={applied} />
    </div>
  )
}

function CardBody({ v, applied }: { v: VacancyItem; applied?: BoardItem }) {
  const labels = useLabels()
  const salary = formatSalary(v.metadata)
  return (
    <Card withBorder padding="xs">
      <Stack gap={4}>
        <Anchor component={Link} to={`/vacancies/${v.id}`} size="sm" fw={600} lineClamp={2}>{v.title}</Anchor>
        <Text size="xs" c="dimmed" lineClamp={1}>
          {[v.company ?? (v.metadata.company as string | undefined), salary, v.source_name].filter(Boolean).join(' · ')}
        </Text>
        <Group gap={4}>
          <CompanyApplicationsBadge v={v} />
          {v.priority != null && <Badge size="xs" variant="light" color={priorityColor(v.priority)}>{labels.priority(v.priority)}</Badge>}
          {v.outcome && <Badge size="xs" variant="outline" color={OUTCOME_COLORS[v.outcome] ?? 'gray'}>{labels.outcome(v.outcome)}</Badge>}
        </Group>
        <Text size="xs" c="dimmed">
          {applied
            ? `отклик ${fromNow(applied.applied_at)} · изменено ${fromNow(applied.last_event_at)}`
            : `опубликовано ${fromNow(v.published_at ?? v.first_seen_at)}`}
        </Text>
      </Stack>
    </Card>
  )
}

function Column({ id, title, items }: { id: string; title: string; items: BoardItem[] }) {
  const { setNodeRef, isOver } = useDroppable({ id })
  return (
    <Paper ref={setNodeRef} withBorder p="xs" className="board-column" bg={isOver ? 'var(--mantine-color-default-hover)' : undefined}>
      <Group justify="space-between" mb="xs">
        <Text fw={600} size="sm">{title}</Text>
        <Badge size="sm" variant="light" color="gray">{items.length}</Badge>
      </Group>
      <Stack gap="xs" mih={80} className="board-column-body">
        {items.map((item) => <BoardCard key={item.vacancy.id} v={item.vacancy} applied={item} />)}
      </Stack>
    </Paper>
  )
}

/** Vacancies with a priority and no application yet, grouped by priority level (spec 002 §4.3). */
function CandidatesColumn({ items }: { items: VacancyItem[] }) {
  const labels = useLabels()
  const { setNodeRef } = useDroppable({ id: CANDIDATES_COLUMN })
  const levels = [...new Set(items.map((v) => v.priority!))]
  return (
    <Paper ref={setNodeRef} withBorder p="xs" className="board-column">
      <Group justify="space-between" mb="xs">
        <Text fw={600} size="sm">С приоритетом</Text>
        <Badge size="sm" variant="light" color="gray">{items.length}</Badge>
      </Group>
      <Stack gap="xs" mih={80} className="board-column-body">
        {levels.map((level) => (
          <Stack key={level} gap="xs">
            <Text size="xs" c="dimmed" tt="uppercase" fw={700}>{labels.priority(level)}</Text>
            {items.filter((v) => v.priority === level).map((v) => <BoardCard key={v.id} v={v} />)}
          </Stack>
        ))}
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
  const filters = { source_id: sourceId ?? undefined, priority: priority.map(Number), q: q.trim() || undefined }
  const board = useBoard(filters)
  const candidates = useBoardCandidates(filters)
  // A candidate dropped on "applied": the apply dialog; cancel leaves it in its column.
  const [applying, setApplying] = useState<VacancyItem | null>(null)
  // A dropped card stays in the target column while the comment dialog is open; cancel moves it back.
  const [pending, setPending] = useState<{ item: BoardItem; column: string; request: ChangeRequest } | null>(null)
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))
  const [dragged, setDragged] = useState<UniqueIdentifier | null>(null)

  const stages = labels.catalog?.stages ?? []
  const columnOf = (item: BoardItem): string => {
    if (pending?.item.vacancy.id === item.vacancy.id) return pending.column
    if (item.vacancy.outcome && !outcomesInStages) return OUTCOME_COLUMN
    return item.vacancy.stage ?? 'applied'
  }
  const items = board.data ?? []
  const inColumn = (id: string) => items.filter((i) => columnOf(i) === id)

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    setDragged(null)
    const candidate = candidates.data?.find((v) => v.id === active.id)
    if (candidate) {
      if (!over || over.id === CANDIDATES_COLUMN) return
      if (over.id === 'applied') setApplying(candidate)
      else notifications.show({ message: 'Сначала отклик: перетащите вакансию в «откликнулся»' })
      return
    }
    const item = items.find((i) => i.vacancy.id === active.id)
    if (!item || !over || over.id === columnOf(item) || over.id === CANDIDATES_COLUMN) return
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
      <PageHeader>Отклики</PageHeader>
      <Group gap="sm" align="end">
        <TextInput placeholder="Заголовок или компания" leftSection={<IconSearch size={16} />} value={q} onChange={(e) => setQ(e.currentTarget.value)} />
        <Select placeholder="Все источники" clearable value={sourceId} onChange={setSourceId}
          data={(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))} />
        <MultiSelect placeholder="Приоритет" value={priority} onChange={setPriority}
          data={(labels.catalog?.priorities ?? []).map((p) => ({ value: String(p.value), label: p.label }))} />
        <Switch label="Вакансии с итогом — в колонках этапов" checked={outcomesInStages} onChange={(e) => setOutcomesInStages(e.currentTarget.checked)} />
      </Group>
      {board.data?.length === 0 && candidates.data?.length === 0 && (
        <Text c="dimmed">Пусто: задайте вакансиям приоритет или откликнитесь в карточке вакансии.</Text>
      )}
      <DndContext sensors={sensors} onDragStart={({ active }) => setDragged(active.id)} onDragEnd={onDragEnd}
        onDragCancel={() => setDragged(null)}>
        {/* Each column scrolls on its own, the board fills the window (spec 011 §5). */}
        <SplitView className="board">
          <CandidatesColumn items={candidates.data ?? []} />
          {stages.map((s) => <Column key={s.value} id={s.value} title={s.label} items={inColumn(s.value)} />)}
          {!outcomesInStages && <Column id={OUTCOME_COLUMN} title="Итог" items={inColumn(OUTCOME_COLUMN)} />}
        </SplitView>
        <DragOverlay>
          {(() => {
            const item = items.find((i) => i.vacancy.id === dragged)
            const candidate = candidates.data?.find((v) => v.id === dragged)
            if (item) return <CardBody v={item.vacancy} applied={item} />
            return candidate ? <CardBody v={candidate} /> : null
          })()}
        </DragOverlay>
      </DndContext>
      {applying && (
        <ApplyModal vacancyId={applying.id} opened onClose={() => setApplying(null)} />
      )}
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
