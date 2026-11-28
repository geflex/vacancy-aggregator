import {
  Alert,
  Anchor,
  Badge,
  Button,
  Group,
  Progress,
  Stack,
  Text,
  Title,
} from '@mantine/core'
import { IconPlayerStop, IconRefresh } from '@tabler/icons-react'
import { useState } from 'react'
import { Link } from 'react-router'

import {
  useFeedReview,
  useFinishFeedReview,
  useResumeFeedReview,
  useStopFeedReview,
} from '../../api/hooks'
import { QueryStatus } from '../QueryStatus'
import { FeedReviewPanel } from './FeedReviewPanel'

const ACTIVE = new Set(['queued', 'running'])

export function FeedReviewCard({ runId }: { runId: number }) {
  const [open, setOpen] = useState(false)
  // Poll fast while the run works, slowly while it waits for the user, never when finished.
  const run = useFeedReview(runId, (query) => {
    const status = query.state.data?.status
    if (status === undefined || status === 'running' || status === 'queued') return 3000
    if (status === 'awaiting_user') return 10000
    return false
  })
  const data = run.data
  const stop = useStopFeedReview(runId)
  const resume = useResumeFeedReview(runId)
  const finish = useFinishFeedReview(runId)

  if (data === undefined) return <QueryStatus query={run} />
  const counts = data.counts
  const total = counts.total ?? 0
  const done = counts.processed ?? 0
  const waiting = counts.pending ?? 0
  const active = ACTIVE.has(data.status)
  return (
    <Stack gap="xs" p="sm" style={{ border: '1px solid var(--mantine-color-gray-3)', borderRadius: 8 }}>
      <Group justify="space-between" wrap="nowrap">
        <Title order={5}>Разбор ленты</Title>
        <Badge size="sm" variant="light" color={active ? 'blue' : data.status === 'failed' ? 'red' : 'gray'}>
          {data.status === 'awaiting_user' ? 'ждёт подтверждения' : data.status}
        </Badge>
      </Group>
      {total > 0 && <Progress value={(done / total) * 100} size="sm" />}
      <Text size="sm">
        Обработано {done} из {total}
        {counts.hide ? ` · скрыть ${counts.hide}` : ''}
        {counts.junk ? ` · удалить ${counts.junk}` : ''}
        {counts.keep ? ` · оставить ${counts.keep}` : ''}
        {counts.skipped ? ` · пропущено ${counts.skipped}` : ''}
        {counts.errors ? ` · ошибки ${counts.errors}` : ''}
      </Text>
      {waiting > 0 && <Text size="sm" c="orange">Ждут подтверждения: {waiting}</Text>}
      {data.error && <Alert color="red" title="Ошибка прогона">{data.error}</Alert>}
      <Group gap="xs">
        <Button size="xs" variant="light" onClick={() => setOpen((v) => !v)}>
          {open ? 'Свернуть' : 'Открыть разбор'}
        </Button>
        {active && (
          <Button size="xs" variant="subtle" color="red" leftSection={<IconPlayerStop size={14} />} onClick={() => stop.mutate()}>
            Остановить
          </Button>
        )}
        {data.status === 'interrupted' && (
          <Button size="xs" variant="light" leftSection={<IconRefresh size={14} />} onClick={() => resume.mutate()}>
            Продолжить
          </Button>
        )}
        {data.status === 'awaiting_user' && (
          <Button size="xs" variant="subtle" onClick={() => finish.mutate()} loading={finish.isPending}>
            Завершить разбор
          </Button>
        )}
        <Anchor size="sm" component={Link} to="/feed">Показать в ленте</Anchor>
      </Group>
      {open && <FeedReviewPanel runId={runId} />}
    </Stack>
  )
}
