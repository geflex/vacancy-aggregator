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
import { IconListCheck, IconPlayerStop, IconRefresh } from '@tabler/icons-react'
import { Link } from 'react-router'

import {
  useFeedReview,
  useFinishFeedReview,
  useResumeFeedReview,
  useStopFeedReview,
} from '../../api/hooks'
import { QueryStatus } from '../QueryStatus'

const ACTIVE = new Set(['queued', 'running'])

/** The stored feed filters as the feed's URL (spec 054 §3.1: «Показать в ленте»). */
function feedLink(filters: Record<string, unknown>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (value === undefined || value === null || value === '' || value === false) continue
    if (Array.isArray(value)) {
      value.forEach((item) => search.append(key, String(item)))
    } else {
      search.set(key, String(value))
    }
  }
  const query = search.toString()
  return query ? `/?${query}` : '/'
}

export function FeedReviewCard({ runId }: { runId: number }) {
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
  const decided = counts.decided ?? counts.processed ?? 0
  const triaged = counts.triaged ?? 0
  const keep = counts.keep ?? 0
  const waiting = counts.pending ?? 0
  const active = ACTIVE.has(data.status)
  return (
    <Stack gap="xs" p="sm" style={{ border: '1px solid var(--mantine-color-default-border)', borderRadius: 8 }}>
      <Group justify="space-between" wrap="nowrap">
        <Title order={5}>Разбор ленты</Title>
        <Badge size="sm" variant="light" color={active ? 'blue' : data.status === 'failed' ? 'red' : 'gray'}>
          {data.status === 'awaiting_user' ? 'ждёт подтверждения' : data.status}
        </Badge>
      </Group>
      {total > 0 && <Progress value={(decided / total) * 100} size="sm" />}
      <Text size="sm">
        Триаж: {triaged} из {total} · Подробный разбор: {decided} из {keep} отобранных
      </Text>
      <Text size="sm" c="dimmed">
        {counts.hide ? `скрыть ${counts.hide} · ` : ''}
        {counts.junk ? `удалить ${counts.junk} · ` : ''}
        {counts.keep ? `оставить ${counts.keep} · ` : ''}
        {counts.skipped ? `пропущено ${counts.skipped} · ` : ''}
        {counts.errors ? `ошибки ${counts.errors} · ` : ''}
        ожидают решения {waiting}
      </Text>
      {data.error && <Alert color="red" title="Ошибка прогона">{data.error}</Alert>}
      <Group gap="xs">
        <Button
          size="xs"
          variant="light"
          leftSection={<IconListCheck size={14} />}
          component={Link}
          to={`/review?run=${runId}`}
        >
          Открыть разбор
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
        <Anchor size="sm" component={Link} to={feedLink(data.filters)}>
          Показать в ленте
        </Anchor>
      </Group>
    </Stack>
  )
}
