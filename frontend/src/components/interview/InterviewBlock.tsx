import { Anchor, Button, Card, Group, Text } from '@mantine/core'
import { IconSchool } from '@tabler/icons-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { useInterviewSessions } from '../../api/interview'
import { formatScore } from '../../lib/interview'
import { StartSessionModal } from './StartSessionModal'

/** On the vacancy's page (spec 026 §8.3): start a session; the sessions of the vacancy so far. */
export function InterviewBlock({ vacancyId }: { vacancyId: number }) {
  const sessions = useInterviewSessions(vacancyId)
  const [open, setOpen] = useState(false)
  const items = sessions.data ?? []
  const last = items[0]
  const active = items.find((s) => s.status === 'active')
  return (
    <Card withBorder py="xs">
      <Group justify="space-between" wrap="nowrap" gap="xs">
        <Text size="sm" c="dimmed" truncate>
          {items.length === 0 ? 'Сессий подготовки нет' : (
            <>
              Сессии: {items.length}
              {last && last.avg_score !== null && !(last.mode === 'exam' && last.status === 'active')
                ? `, последняя — ${formatScore(last.avg_score)} из 4` : ''}
              {' · '}
              <Anchor size="sm" component={Link} to={`/interview/${(active ?? last).id}`}>{active ? 'продолжить' : 'открыть'}</Anchor>
            </>
          )}
        </Text>
        <Button size="xs" variant="light" leftSection={<IconSchool size={14} />} onClick={() => setOpen(true)} style={{ flexShrink: 0 }}>
          Подготовиться к собеседованию
        </Button>
      </Group>
      <StartSessionModal vacancyId={vacancyId} opened={open} onClose={() => setOpen(false)} />
    </Card>
  )
}
