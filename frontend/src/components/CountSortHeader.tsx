import { Group, Table, Text, Tooltip, UnstyledButton } from '@mantine/core'
import { IconArrowsSort, IconSortAscending, IconSortDescending } from '@tabler/icons-react'
import type { CountOrder } from '../lib/countSort'

/**
 * A clickable table header: `order` is the column's direction when it is the active sort,
 * `null` when the table is sorted by something else.
 */
export function SortHeader({ label, order, hint, onClick, w, right }: {
  label: string
  order: 'asc' | 'desc' | null
  hint: string
  onClick: () => void
  w?: number
  right?: boolean
}) {
  const icon = (() => {
    const Icon = order === 'asc' ? IconSortAscending : order === 'desc' ? IconSortDescending : IconArrowsSort
    return <Icon size={14} opacity={order ? 1 : 0.4} />
  })()
  return (
    <Table.Th w={w} ta={right ? 'right' : undefined}>
      <Tooltip label={hint} openDelay={400}>
        <UnstyledButton onClick={onClick}>
          <Group gap={2} wrap="nowrap" justify={right ? 'end' : 'start'}>
            {right && icon}
            <Text size="sm" fw={600}>{label}</Text>
            {!right && icon}
          </Group>
        </UnstyledButton>
      </Tooltip>
    </Table.Th>
  )
}

const HINT: Record<'desc' | 'asc' | 'none', string> = {
  none: 'Сортировать по убыванию',
  desc: 'Сортировать по возрастанию',
  asc: 'Вернуть порядок реестра',
}

/** The registries' «Вакансий» header: a click cycles descending → ascending → the registry order. */
export function CountSortHeader({ order, onCycle, w = 90 }: { order: CountOrder; onCycle: () => void; w?: number }) {
  return <SortHeader label="Вакансий" order={order} hint={HINT[order ?? 'none']} onClick={onCycle} w={w} right />
}
