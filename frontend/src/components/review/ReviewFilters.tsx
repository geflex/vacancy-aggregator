// The queue panel: status, decision, run, priority and sort (spec 054 §3.3).

import { ActionIcon, Group, SegmentedControl, Select, Switch, Tooltip } from '@mantine/core'
import { IconSortAscending, IconSortDescending } from '@tabler/icons-react'

import type {
  ReviewDecisionFilter,
  ReviewFacets,
  ReviewSort,
  ReviewStatus,
} from '../../api/types'

export interface ReviewFiltersValue {
  status: ReviewStatus
  decision: ReviewDecisionFilter
  run: number | null
  sort: ReviewSort
  prio: boolean
  order: 'desc' | 'asc'
}

const DECISIONS: { value: ReviewDecisionFilter; label: string }[] = [
  { value: 'any', label: 'Любое решение' },
  { value: 'delete', label: 'Удалить' },
  { value: 'hide', label: 'Скрыть' },
  { value: 'high', label: 'Высокий приоритет' },
  { value: 'medium', label: 'Средний приоритет' },
  { value: 'low', label: 'Низкий приоритет' },
  { value: 'metadata', label: 'Метаданные' },
  { value: 'note', label: 'Только заметка' },
  { value: 'none', label: 'Без действий' },
]

export function ReviewFilters({
  value,
  facets,
  onChange,
}: {
  value: ReviewFiltersValue
  facets: ReviewFacets
  onChange: (next: Partial<ReviewFiltersValue>) => void
}) {
  const decisionsTotal = Object.values(facets.decisions).reduce((sum, n) => sum + n, 0)
  const statuses = [
    { key: 'awaiting' as const, label: 'Ожидают' },
    { key: 'applied' as const, label: 'Применённые' },
    { key: 'rejected' as const, label: 'Отклонённые' },
    { key: 'all' as const, label: 'Все' },
  ]
  const count = (key: ReviewStatus) => facets.status[key] ?? 0
  return (
    <Group gap="xs" wrap="wrap" align="center">
      <SegmentedControl
        size="xs"
        value={value.status}
        onChange={(status) => onChange({ status: status as ReviewStatus })}
        data={statuses.map((status) => ({
          value: status.key,
          label: (
            <Group gap={4} wrap="nowrap">
              <span>{status.label}</span>
              <span style={{ opacity: 0.65 }}>{count(status.key)}</span>
            </Group>
          ),
        }))}
      />
      <Select
        size="xs"
        w={210}
        allowDeselect={false}
        value={value.decision}
        onChange={(decision) =>
          onChange({ decision: (decision ?? 'any') as ReviewDecisionFilter })
        }
        data={DECISIONS.map((decision) => ({
          value: decision.value,
          label:
            decision.value === 'any'
              ? `${decision.label} (${decisionsTotal})`
              : `${decision.label} (${facets.decisions[decision.value] ?? 0})`,
        }))}
      />
      <Select
        size="xs"
        w={220}
        allowDeselect={false}
        value={value.run === null ? 'all' : String(value.run)}
        onChange={(run) => onChange({ run: run && run !== 'all' ? Number(run) : null })}
        data={[
          { value: 'all', label: `Все разборы (${facets.status.all ?? 0})` },
          ...facets.runs.map((run) => ({
            value: String(run.id),
            label: `${run.title} (${run.count})`,
          })),
        ]}
      />
    </Group>
  )
}

/** Priority switch, sort field and the order toggle — in the summary row, right-aligned. */
export function ReviewSort({
  value,
  onChange,
}: {
  value: ReviewFiltersValue
  onChange: (next: Partial<ReviewFiltersValue>) => void
}) {
  const asc = value.order === 'asc'
  return (
    <Group gap="xs" wrap="nowrap" align="center">
      <Switch
        size="xs"
        label="По приоритету"
        checked={value.prio}
        onChange={(event) => onChange({ prio: event.currentTarget.checked })}
      />
      <Select
        size="xs"
        w={260}
        allowDeselect={false}
        value={value.sort}
        onChange={(sort) => onChange({ sort: (sort ?? 'published') as ReviewSort })}
        data={[
          { value: 'match', label: 'По совпадению навыков профиля' },
          { value: 'published', label: 'По дате первой публикации' },
          { value: 'last_published', label: 'По дате последней публикации' },
          { value: 'first_seen', label: 'По дате обнаружения' },
        ]}
      />
      <Tooltip label={asc ? 'По возрастанию' : 'По убыванию'}>
        <ActionIcon
          variant="default"
          size="md"
          onClick={() => onChange({ order: asc ? 'desc' : 'asc' })}
          aria-label="Направление сортировки"
        >
          {asc ? <IconSortAscending size={16} /> : <IconSortDescending size={16} />}
        </ActionIcon>
      </Tooltip>
    </Group>
  )
}
