import { Badge, Group, Stack, Text } from '@mantine/core'

import type { CvCompareList } from '../../../api/types'
import { SideBySide } from './SideBySide'

/** One ordered list with its nested lists: a company's stack and achievements, a group's skills
 * (spec 032 §3.4). The nested lists follow the list so both sides stay two columns. */
export function OrderedComparison({ list, aligned, nested = false }: {
  list: CvCompareList
  aligned: boolean
  nested?: boolean
}) {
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
      <SideBySide list={list} aligned={aligned} />
      {list.rows.map((row) => row.children.length > 0 && (
        <Stack key={row.key} gap="xs" pl="md">
          <Text size="sm" fw={600} style={{ borderTop: '1px solid var(--mantine-color-default-border)', paddingTop: 6 }}>
            {row.left?.text ?? row.right?.text}
          </Text>
          {row.children.map((child) => (
            <OrderedComparison key={child.key} list={child} aligned={aligned} nested />
          ))}
        </Stack>
      ))}
    </Stack>
  )
}