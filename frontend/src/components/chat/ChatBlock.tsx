import { Anchor, Button, Card, Group, Text, Tooltip } from '@mantine/core'
import { IconMessage } from '@tabler/icons-react'
import { Link } from 'react-router'

import { useChats } from '../../api/chat'
import { fromNow } from '../../lib/format'

/** On the vacancy's page (spec 045 §10.1): the chats of this vacancy and the way in. */
export function ChatBlock({ vacancyId }: { vacancyId: number }) {
  const chats = useChats(vacancyId)
  const items = chats.data ?? []
  const last = items[0]
  const line = items.length
    ? `Чатов: ${items.length}${last ? ` · последний ${fromNow(last.last_message_at ?? last.created_at)}` : ''}`
    : 'Чат по вакансии'
  return (
    <Card withBorder py="xs">
      <Group justify="space-between" wrap="nowrap" gap="xs">
        <Group gap={6} wrap="nowrap" style={{ minWidth: 0 }}>
          <Tooltip label={last?.last_message ?? line} openDelay={400}>
            <Text size="sm" c="dimmed" truncate>{line}</Text>
          </Tooltip>
          {items.length > 0 && (
            <Anchor size="sm" component={Link} to={`/vacancies/${vacancyId}/chat`}
              style={{ flexShrink: 0 }}>
              Открыть
            </Anchor>
          )}
        </Group>
        <Button size="xs" variant="light" leftSection={<IconMessage size={14} />} style={{ flexShrink: 0 }}
          component={Link} to={`/vacancies/${vacancyId}/chat?new=1`}>
          {items.length ? 'Новый чат' : 'Начать'}
        </Button>
      </Group>
    </Card>
  )
}
