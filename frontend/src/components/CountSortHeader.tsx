import { Group, Table, Text, Tooltip, UnstyledButton } from '@mantine/core'
import { IconArrowsSort, IconSortAscending, IconSortDescending } from '@tabler/icons-react'
import type { ReactNode } from 'react'

import { clickHint, nextCountOrder, type CountOrder, type SortDir } from '../lib/tableSort'

const JUSTIFY = { left: 'flex-start', center: 'center', right: 'flex-end' } as const

/**
 * A clickable table header (spec 001 §8.0): `order` is the column's direction when it is the
 * active sort, `null` when the table is sorted by something else or not at all.
 */
export function SortHeader({ label, order, hint, onClick, w, align = 'left', size = 'sm' }: {
  label: ReactNode
  order: SortDir | null
  hint: ReactNode
  onClick: () => void
  w?: number
  align?: 'left' | 'center' | 'right'
  size?: 'xs' | 'sm'
}) {
  const Icon = order === 'asc' ? IconSortAscending : order === 'desc' ? IconSortDescending : IconArrowsSort
  const icon = <Icon size={14} opacity={order ? 1 : 0.4} style={{ flexShrink: 0 }} />
  return (
    <Table.Th w={w} ta={align}>
      <Tooltip label={hint} multiline maw={280} openDelay={400}>
        <UnstyledButton onClick={onClick}>
          <Group gap={2} wrap="nowrap" justify={JUSTIFY[align]}>
            {align === 'right' && icon}
            <Text size={size} fw={600}>{label}</Text>
            {align !== 'right' && icon}
          </Group>
        </UnstyledButton>
      </Tooltip>
    </Table.Th>
  )
}

/** The registries' «Вакансий» header: a click cycles descending → ascending → the registry order. */
export function CountSortHeader({ order, onCycle, w = 90 }: { order: CountOrder; onCycle: () => void; w?: number }) {
  const next = nextCountOrder(order)
  return (
    <SortHeader label="Вакансий" order={order} hint={next ? clickHint({ by: 'count', dir: next }, 'number') : 'Вернуть порядок реестра'}
      onClick={onCycle} w={w} align="right" />
  )
}
