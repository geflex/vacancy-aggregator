import { Badge, Group, Stack, Text } from '@mantine/core'

import type { CvCompareList, CvCompareListRow } from '../../../api/types'
import { SideBySide } from './SideBySide'

/** Is there anything to compare in this list, its items or its nested lists (spec 032 §3.2). */
function hasDifference(list: CvCompareList): boolean {
  if (list.order_changed) return true
  const left = new Set(list.left.map((i) => i.key))
  const right = new Set(list.right.map((i) => i.key))
  if (list.left.some((i) => !right.has(i.key) || i.changed)) return true
  if (list.right.some((i) => !left.has(i.key) || i.changed)) return true
  return list.rows.some((row) => row.children.some(hasDifference))
}

function rowDifference(row: CvCompareListRow): boolean {
  return (
    !row.left ||
    !row.right ||
    !!row.left.changed ||
    !!row.right.changed ||
    row.children.some(hasDifference)
  )
}

/** One ordered list with its nested lists: a company's stack and achievements, a group's skills
 * (spec 032 §3.4). The nested lists follow the list so both sides stay two columns. */
export function OrderedComparison({ list, aligned, onlyDiff, nested = false }: {
  list: CvCompareList
  aligned: boolean
  /** Keep only what differs; a list with a changed order stays whole (spec 032 §3.2). */
  onlyDiff: boolean
  nested?: boolean
}) {
  if (onlyDiff && !hasDifference(list)) return null
  const rows = onlyDiff && !list.order_changed ? list.rows.filter(rowDifference) : list.rows
  const leftKeys = new Set(rows.flatMap((row) => (row.left ? [row.left.key] : [])))
  const rightKeys = new Set(rows.flatMap((row) => (row.right ? [row.right.key] : [])))
  const shown: CvCompareList = onlyDiff && !list.order_changed
    ? { ...list, rows, left: list.left.filter((i) => leftKeys.has(i.key)), right: list.right.filter((i) => rightKeys.has(i.key)) }
    : list
  return (
    <Stack gap="xs" pl={nested ? 'md' : 0}>
      <Group gap="xs">
        <Text size={nested ? 'xs' : 'sm'} fw={600} c={nested ? 'dimmed' : undefined} tt={nested ? 'uppercase' : undefined}>
          {list.label}
        </Text>
        {list.order_changed && (
          <Badge size="xs" color="orange" variant="light">порядок изменён</Badge>
        )}
      </Group>
      <SideBySide list={shown} aligned={aligned} />
      {rows.map((row) => row.children.some((child) => !onlyDiff || hasDifference(child)) && (
        <Stack key={row.key} gap="xs" pl="md">
          <Text size="sm" fw={600} style={{ borderTop: '1px solid var(--mantine-color-default-border)', paddingTop: 6 }}>
            {row.left?.text ?? row.right?.text}
          </Text>
          {row.children.map((child) => (
            <OrderedComparison key={child.key} list={child} aligned={aligned} onlyDiff={onlyDiff} nested />
          ))}
        </Stack>
      ))}
    </Stack>
  )
}