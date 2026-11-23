import { Alert, Anchor, Badge, Group, Stack, Text } from '@mantine/core'
import { Link } from 'react-router'

import type { CvCompareSide } from '../../../api/types'
import { EditsBadge } from '../EditsBadge'

/** One side of a comparison: name, language, own edits and issues (spec 032 §5). */
export function SideSummary({ side }: { side: CvCompareSide }) {
  return (
    <Stack gap={4} style={{ minWidth: 0 }}>
      <Group gap="xs" wrap="nowrap">
        <Text fw={600} truncate>{side.name}</Text>
        <Badge size="sm" variant="light">{side.lang.toUpperCase()}</Badge>
        <EditsBadge count={side.own.count} summary={side.own.summary} />
      </Group>
      <Group gap="xs">
        {side.kind === 'variant' && side.id !== null && (
          <Anchor component={Link} to={`/cv/${side.id}`} size="sm">Открыть</Anchor>
        )}
        {side.inherited.count > 0 && (
          <Text size="xs" c="dimmed">унаследовано правок: {side.inherited.count}</Text>
        )}
        {side.errors.length > 0 && <Badge size="xs" color="red">ошибок: {side.errors.length}</Badge>}
        {side.warnings.length > 0 && <Badge size="xs" color="yellow">предупреждений: {side.warnings.length}</Badge>}
        {side.orphans.length > 0 && <Badge size="xs" color="orange">осиротевших: {side.orphans.length}</Badge>}
      </Group>
    </Stack>
  )
}

/** Errors and orphaned edits of one side: they are not a difference (spec 032 §3.2). */
export function SideIssues({ side }: { side: CvCompareSide }) {
  if (!side.errors.length && !side.orphans.length) return null
  return (
    <Stack gap={6}>
      {side.errors.length > 0 && (
        <Alert color="red" p="xs" title={`Ошибки — ${side.name}: PDF не соберётся`}>
          {side.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      {side.orphans.length > 0 && (
        <Alert color="orange" p="xs" title={`Правки без элемента — ${side.name}`}>
          {side.orphans.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
    </Stack>
  )
}
