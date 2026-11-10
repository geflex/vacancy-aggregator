import { Group, Table, Text, Tooltip, UnstyledButton } from '@mantine/core'
import { IconArrowsSort, IconSortAscending, IconSortDescending } from '@tabler/icons-react'
import type { CountOrder } from '../lib/countSort'

const HINT: Record<'desc' | 'asc' | 'none', string> = {
  none: 'Сортировать по убыванию',
  desc: 'Сортировать по возрастанию',
  asc: 'Вернуть порядок реестра',
}

/** The «Вакансий» column header: a click cycles descending → ascending → the registry order. */
export function CountSortHeader({ order, onCycle, w = 90 }: { order: CountOrder; onCycle: () => void; w?: number }) {
  const key = order ?? 'none'
  const Icon = order === 'asc' ? IconSortAscending : order === 'desc' ? IconSortDescending : IconArrowsSort
  return (
    <Table.Th w={w} ta="right">
      <Tooltip label={HINT[key]} openDelay={400}>
        <UnstyledButton onClick={onCycle}>
          <Group gap={2} wrap="nowrap" justify="end">
            <Icon size={14} opacity={order ? 1 : 0.4} />
            <Text size="sm" fw={600}>Вакансий</Text>
          </Group>
        </UnstyledButton>
      </Tooltip>
    </Table.Th>
  )
}
