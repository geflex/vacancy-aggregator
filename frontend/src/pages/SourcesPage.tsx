import { Anchor, Badge, Button, Card, Group, Select, Stack, Table, Text, Title, Tooltip } from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconPlayerPlay } from '@tabler/icons-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { useRunSources, useRuns, useSources } from '../api/hooks'
import type { EnqueueResult, RunOut } from '../api/types'
import { PLATFORM_LABELS, RUN_STATUS, formatDate, fromNow } from '../lib/format'

function StatusBadge({ run }: { run: RunOut | null }) {
  if (!run) return <Text size="sm" c="dimmed">не запускался</Text>
  const info = RUN_STATUS[run.status]
  return (
    <Tooltip label={run.error} disabled={!run.error} multiline maw={400}>
      <Badge color={info.color} variant="light">{info.label}</Badge>
    </Tooltip>
  )
}

function counters(r: RunOut) {
  return `получено ${r.fetched} · подошло ${r.matched} · новых ${r.created} · обновлено ${r.updated}` +
    (r.skipped ? ` · исключено ${r.skipped}` : '')
}

const TRIGGERS: Record<string, string> = { schedule: 'по расписанию', manual: 'вручную', cli: 'CLI', refresh: 'обновление вакансии' }

export function SourcesPage() {
  const sources = useSources()
  const run = useRunSources()
  const [historySource, setHistorySource] = useState<string | null>(null)
  const anyRunning = !!sources.data?.some((s) => s.running)
  const runs = useRuns(historySource ?? undefined, anyRunning)

  const report = (r: EnqueueResult) =>
    notifications.show({
      message: r.queued.length
        ? `Запущено: ${r.queued.join(', ')}${r.busy.length ? `. Уже выполняются: ${r.busy.join(', ')}` : ''}`
        : 'Уже выполняется',
    })

  return (
    <Stack maw={1300}>
      <Group justify="space-between">
        <Title order={3}>Источники</Title>
        <Button leftSection={<IconPlayerPlay size={16} />} loading={run.isPending} onClick={() => run.mutate(undefined, { onSuccess: report })}>
          Запустить все
        </Button>
      </Group>
      <Card withBorder p={0}>
        <Table highlightOnHover verticalSpacing="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Источник</Table.Th>
              <Table.Th>Расписание</Table.Th>
              <Table.Th>Вакансий</Table.Th>
              <Table.Th>Последний прогон</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {sources.data?.map((s) => (
              <Table.Tr key={s.id} opacity={s.enabled ? 1 : 0.6}>
                <Table.Td>
                  <Anchor component={Link} to={`/feed/${s.id}`} fw={500}>{s.name}</Anchor>
                  <Text size="xs" c="dimmed">
                    {PLATFORM_LABELS[s.platform] ?? s.platform} · {s.id}
                    {!s.enabled && ' · выключен'}
                    {!s.in_config && s.platform !== 'manual' && ' · удалён из настроек'}
                  </Text>
                  {s.url && <Anchor size="xs" href={s.url} target="_blank">{s.url}</Anchor>}
                  {s.search_urls.map((u) => (
                    <Anchor key={u.url} size="xs" href={u.url} target="_blank" rel="noopener noreferrer" display="block" lineClamp={1}>
                      Выдача: {u.label}
                    </Anchor>
                  ))}
                </Table.Td>
                <Table.Td><Text size="sm">{s.schedule ?? '—'}</Text></Table.Td>
                <Table.Td>
                  <Text size="sm">{s.total}</Text>
                  {s.new_count > 0 && <Text size="xs" c="orange">новых {s.new_count}</Text>}
                </Table.Td>
                <Table.Td>
                  <Group gap="xs">
                    {s.running ? <Badge color="blue" variant="light">выполняется</Badge> : <StatusBadge run={s.last_run} />}
                    {s.last_run && <Text size="xs" c="dimmed">{fromNow(s.last_run.finished_at ?? s.last_run.requested_at)}</Text>}
                  </Group>
                  {s.last_run && s.last_run.status !== 'queued' && <Text size="xs" c="dimmed">{counters(s.last_run)}</Text>}
                  {s.last_run?.error && <Text size="xs" c="red" lineClamp={2}>{s.last_run.error}</Text>}
                </Table.Td>
                <Table.Td>
                  {s.platform !== 'manual' && (
                    <Button size="xs" variant="light" disabled={!s.in_config} loading={s.running}
                      onClick={() => run.mutate([s.id], { onSuccess: report })}>
                      Запустить
                    </Button>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>

      <Group justify="space-between" mt="md">
        <Title order={4}>История прогонов</Title>
        <Select placeholder="Все источники" clearable w={260} value={historySource} onChange={setHistorySource}
          data={(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))} />
      </Group>
      <Card withBorder p={0}>
        <Table verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Время</Table.Th>
              <Table.Th>Источник</Table.Th>
              <Table.Th>Запуск</Table.Th>
              <Table.Th>Статус</Table.Th>
              <Table.Th>Результат</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {runs.data?.map((r) => (
              <Table.Tr key={r.id}>
                <Table.Td><Text size="sm">{formatDate(r.started_at ?? r.requested_at)}</Text></Table.Td>
                <Table.Td><Text size="sm">{r.source_id}</Text></Table.Td>
                <Table.Td><Text size="sm">{TRIGGERS[r.trigger] ?? r.trigger}</Text></Table.Td>
                <Table.Td><StatusBadge run={r} /></Table.Td>
                <Table.Td>
                  <Text size="xs">{counters(r)}</Text>
                  {r.error && <Text size="xs" c="red">{r.error}</Text>}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>
    </Stack>
  )
}
