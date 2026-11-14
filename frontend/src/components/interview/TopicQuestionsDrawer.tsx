import { Anchor, Badge, Drawer, Group, Stack, Text, Tooltip } from '@mantine/core'
import { useState } from 'react'
import { Link } from 'react-router'

import { useInterviewTopics, useTopicAnswers } from '../../api/interview'
import type { InterviewTopicAnswer } from '../../api/types'
import { formatDate, formatDay } from '../../lib/format'
import { dots, formatScore, MODE_LABELS, scoreColor } from '../../lib/interview'
import { ItemAccordion } from '../ItemAccordion'
import { AnswerDetail } from './AnswerDetail'
import { QueryStatus } from '../QueryStatus'

const hidden = (a: InterviewTopicAnswer) => a.session.mode === 'exam' && a.session.status === 'active'

function outcome(a: InterviewTopicAnswer): string {
  if (a.answered_at === null) return 'без ответа'
  if (a.answer === null) return 'не знаю'
  return hidden(a) ? 'оценка — после экзамена' : `балл ${formatScore(a.score)}`
}

/** «Вопросы: <тема>» (spec 026 §8.5): every question on the topic from every session, newest first. */
export function TopicQuestionsDrawer({ topic, onClose }: { topic: string | null; onClose: () => void }) {
  const answers = useTopicAnswers(topic)
  const stats = useInterviewTopics()
  const [open, setOpen] = useState<string | null>(null)
  const stat = stats.data?.find((t) => t.topic === topic)
  const items = answers.data ?? []
  return (
    <Drawer opened={topic !== null} onClose={onClose} position="right" size={560}
      title={<Text fw={600}>Вопросы: {topic}</Text>}
      onExitTransitionEnd={() => setOpen(null)}>
      <Stack gap="sm">
        {stat && (
          <Group gap={6}>
            <Text size="xs" c="dimmed">
              Ответов {stat.answers}{stat.dont_know ? ` (${stat.dont_know} не знаю)` : ''} · ящик {stat.box} · повторить{' '}
              {stat.due ? 'пора' : formatDay(stat.due_at)} · средний балл
            </Text>
            <Badge size="sm" variant="light" color={scoreColor(stat.avg_score)}>{formatScore(stat.avg_score)}</Badge>
          </Group>
        )}
        {answers.data === undefined ? (
          <QueryStatus query={answers} size="sm" py="md" />
        ) : items.length === 0 ? (
          <Text size="sm" c="dimmed">Вопросов по теме пока не было.</Text>
        ) : (
          <ItemAccordion
            items={items}
            keyOf={(a) => String(a.id)}
            value={open}
            onChange={setOpen}
            title={(a) => (
              <Tooltip label={a.question} multiline w={420} openDelay={400}>
                <span>{a.question}</span>
              </Tooltip>
            )}
            summary={(a) => [
              formatDate(a.asked_at),
              a.subtopic,
              dots(a.difficulty),
              outcome(a),
              a.session.status === 'abandoned' ? 'сессия брошена' : '',
            ].filter(Boolean).join(' · ')}
            actions={() => null}
          >
            {(a) => (
              <Stack gap="xs">
                <AnswerDetail answer={a} hideGrade={hidden(a)} />
                <Text size="xs" c="dimmed">
                  Сессия:{' '}
                  <Anchor size="xs" component={Link} to={`/interview/${a.session.id}`} onClick={onClose}>
                    {formatDate(a.session.created_at)} · {a.session.kind === 'review' ? 'Повторение' : a.session.vacancy_title || 'Вакансия удалена'}
                  </Anchor>
                  {' '}· {MODE_LABELS[a.session.mode]}
                  {hidden(a) ? ' · оценки — после завершения' : ''}
                </Text>
              </Stack>
            )}
          </ItemAccordion>
        )}
      </Stack>
    </Drawer>
  )
}
