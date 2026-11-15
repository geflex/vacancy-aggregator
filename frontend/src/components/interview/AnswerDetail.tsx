import { Badge, Box, Checkbox, Divider, Group, List, Stack, Text } from '@mantine/core'

import { useMarkGrade } from '../../api/interview'
import type { InterviewAnswer } from '../../api/types'
import { dots, SCORE_LABELS, scoreColor } from '../../lib/interview'
import { QuestionUsage } from './Usage'

/** A question with the answer and, unless hidden, its grade: what was right, what was missing, the
 * reference; a mark that the grade is wrong (a candidate for the eval set); the tokens and the
 * time of its steps (spec 026 §7.1) — shown in an exam too, they don't give the grade away. */
export function AnswerDetail({ answer, hideGrade }: { answer: InterviewAnswer; hideGrade: boolean }) {
  const mark = useMarkGrade()
  const wrong = mark.isPending && mark.variables?.id === answer.id ? mark.variables.wrong : answer.wrong_grade
  return (
    <Stack gap="xs">
      <Group gap={6}>
        <Badge size="sm" variant="light">{answer.topic}</Badge>
        {answer.subtopic && <Badge size="sm" variant="outline" color="gray">{answer.subtopic}</Badge>}
        <Text size="xs" c="dimmed">{dots(answer.difficulty)}</Text>
        {!hideGrade && answer.score !== null && (
          <Badge size="sm" color={scoreColor(answer.score)}>{answer.score} из 4 — {SCORE_LABELS[answer.score]}</Badge>
        )}
      </Group>
      <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{answer.question}</Text>
      <Box p="xs" style={{ background: 'var(--mantine-color-default-hover)', borderRadius: 'var(--mantine-radius-sm)' }}>
        <Text size="xs" c="dimmed" mb={2}>Ответ</Text>
        {answer.answer === null ? (
          <Text size="sm" c="dimmed">Не знаю</Text>
        ) : (
          <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{answer.answer}</Text>
        )}
      </Box>
      {!hideGrade && (
        <>
          {answer.correct && (
            <Stack gap={2}>
              <Text size="xs" fw={600} c="green.8">Верно</Text>
              <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{answer.correct}</Text>
            </Stack>
          )}
          {answer.missing.length > 0 && (
            <Stack gap={2}>
              <Text size="xs" fw={600} c="orange.8">Не хватило</Text>
              <List size="sm" spacing={2}>{answer.missing.map((m, i) => <List.Item key={i}>{m}</List.Item>)}</List>
            </Stack>
          )}
          {answer.reference && (
            <Stack gap={2}>
              <Text size="xs" fw={600}>Эталон</Text>
              <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{answer.reference}</Text>
            </Stack>
          )}
          {answer.answer !== null && (
            <>
              <Divider />
              <Checkbox size="xs" label="Оценка неверна — кандидат в eval-набор" checked={wrong}
                onChange={(e) => mark.mutate({ id: answer.id, wrong: e.currentTarget.checked })} />
            </>
          )}
        </>
      )}
      <QuestionUsage usage={answer.usage} />
    </Stack>
  )
}
