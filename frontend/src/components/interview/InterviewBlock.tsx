import { Anchor, Button, Card, Group, Text, Tooltip } from '@mantine/core'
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
  const scored = last && last.avg_score !== null && !(last.mode === 'exam' && last.status === 'active')
  const line = items.length
    ? `Сессий: ${items.length}${scored ? ` · последняя ${formatScore(last.avg_score)} из 4` : ''}`
    : 'Подготовка к собеседованию'
  return (
    <Card withBorder py="xs">
      <Group justify="space-between" wrap="nowrap" gap="xs">
        <Group gap={6} wrap="nowrap" style={{ minWidth: 0 }}>
          <Tooltip label={line} openDelay={400}>
            <Text size="sm" c="dimmed" truncate>{line}</Text>
          </Tooltip>
          {(active ?? last) && (
            <Anchor size="sm" component={Link} to={`/interview/${(active ?? last).id}`} style={{ flexShrink: 0 }}>
              {active ? 'продолжить' : 'открыть'}
            </Anchor>
          )}
        </Group>
        <Button size="xs" variant="light" leftSection={<IconSchool size={14} />} onClick={() => setOpen(true)} style={{ flexShrink: 0 }}>
          Подготовиться
        </Button>
      </Group>
      <StartSessionModal vacancyId={vacancyId} opened={open} onClose={() => setOpen(false)} />
    </Card>
  )
}
