import { Badge, Group, Text, Tooltip } from '@mantine/core'

import type { InterviewSessionTopic } from '../../api/types'
import { dots } from '../../lib/interview'

const SHOWN = 3

/** The session's topics in a table cell (spec 026 §8.2): the first few, «+N» for the rest; the full
 * list on hover. */
export function TopicBadgesCell({ topics }: { topics: string[] }) {
  if (!topics.length) return <Text size="sm" c="dimmed">—</Text>
  const rest = topics.length - SHOWN
  return (
    <Tooltip label={topics.join(', ')} multiline maw={360} openDelay={300}>
      <Group gap={4}>
        {topics.slice(0, SHOWN).map((t) => (
          <Badge key={t} size="sm" variant="light" color="gray" maw={140} style={{ flexShrink: 0 }}>{t}</Badge>
        ))}
        {rest > 0 && <Badge size="sm" variant="outline" color="gray" style={{ flexShrink: 0 }}>+{rest}</Badge>}
      </Group>
    </Tooltip>
  )
}

/** The session's topics on its page (spec 026 §8.1): how many questions each has had; a click shows
 * the topic's questions. */
export function SessionTopics({ topics, asked, review, onOpen }: {
  topics: InterviewSessionTopic[]
  asked: Record<string, number>
  review: boolean
  onOpen: (topic: string) => void
}) {
  if (!topics.length) return null
  return (
    <Group gap={4}>
      <Text size="xs" c="dimmed" mr={2}>Темы:</Text>
      {topics.map((t) => {
        const n = asked[t.topic] ?? 0
        const hint = [
          review ? '' : t.weight >= 1 ? 'обязательный навык' : 'желательный навык',
          `стартовая сложность ${dots(t.difficulty)}`,
          t.due ? 'пора повторять' : '',
          n ? `вопросов: ${n}` : 'вопросов ещё не было',
        ].filter(Boolean).join(' · ')
        return (
          <Tooltip key={t.topic} label={hint} openDelay={300}>
            <Badge size="sm" variant={n ? 'light' : 'outline'} color={n ? 'blue' : 'gray'}
              style={{ cursor: 'pointer' }} onClick={() => onOpen(t.topic)}>
              {t.topic}{n ? ` · ${n}` : ''}
            </Badge>
          </Tooltip>
        )
      })}
    </Group>
  )
}
