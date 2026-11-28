import { Alert, Anchor, Badge, Box, Button, Card, Code, Group, Loader, Stack, Switch, Table, Text, Textarea, Title, Tooltip } from '@mantine/core'
import { useQueryClient } from '@tanstack/react-query'
import { IconArrowRight, IconFlag, IconQuestionMark, IconRefresh, IconSend } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError } from '../api/client'
import { answerSession, continueSession, finishSession, interviewKeys, useInterviewSession } from '../api/interview'
import type { InterviewAnswer, InterviewEvent, InterviewSession, InterviewSummaryTopic } from '../api/types'
import { AnswerDetail } from '../components/interview/AnswerDetail'
import { Header } from '../components/interview/SortTable'
import { SessionTopics } from '../components/interview/TopicBadges'
import { TopicQuestionsDrawer } from '../components/interview/TopicQuestionsDrawer'
import { QuestionUsage, SessionUsage } from '../components/interview/Usage'
import { ItemAccordion } from '../components/ItemAccordion'
import { FoldCard } from '../components/FoldCard'
import { PageHeader } from '../components/PageHeader'
import { formatDay } from '../lib/format'
import { dots, formatScore, MODE_LABELS, scoreColor, sortRows, STATUS, STEP_LABELS } from '../lib/interview'
import type { ColumnSort } from '../lib/tableSort'
import { QueryStatus } from '../components/QueryStatus'

type Runner = (onEvent: (e: InterviewEvent) => void, signal: AbortSignal) => Promise<void>

/** A session of interview preparation (spec 026 §8.1): the question, the answer, the grade (at
 * once in «Тренировка», in the summary in «Экзамен»), the past questions and the summary. */
export function InterviewSessionPage() {
  const id = Number(useParams().id)
  const session = useInterviewSession(id)
  const qc = useQueryClient()
  const [step, setStep] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  // «Тренировка»: the grade just given stays in place of the next question until «Дальше».
  const [showGradeOf, setShowGradeOf] = useState<number | null>(null)
  const [openPast, setOpenPast] = useState<string | null>(null)
  const [topicOpen, setTopicOpen] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)
  const autoContinued = useRef(false)
  const s = session.data
  const busy = step !== null

  useEffect(() => () => abort.current?.abort(), [])

  const run = async (runner: Runner) => {
    if (busy) return
    const controller = new AbortController()
    abort.current = controller
    setError(null)
    setStep('…')
    try {
      await runner((e) => {
        if ('step' in e) setStep(e.step)
        else if ('grade' in e && s?.mode === 'train') setShowGradeOf(e.grade.n)
        else if ('error' in e) setError(e.error)
      }, controller.signal)
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof ApiError ? err.message : String(err))
    } finally {
      abort.current = null
      setStep(null)
      await qc.invalidateQueries({ queryKey: interviewKeys.all })
    }
  }

  // A step cut off (a reload during grading, a failed provider) goes on once by itself.
  useEffect(() => {
    if (!s || busy || autoContinued.current) return
    if (s.status === 'active' && (s.state === 'pending' || s.state === 'new')) {
      autoContinued.current = true
      void run((on, signal) => continueSession(id, on, signal))
    }
  })

  if (session.data === undefined) return <QueryStatus query={session} size="sm" py="md" />
  if (!s) return <Alert color="red">Сессия не найдена</Alert>

  const active = s.status === 'active'
  const hideGrades = s.mode === 'exam' && active
  const answered = s.answers.filter((a) => a.answered_at !== null)
  const current = s.answers.find((a) => a.answered_at === null) ?? null
  const shownGrade = showGradeOf !== null ? s.answers.find((a) => a.n === showGradeOf && a.answered_at) : undefined
  const past = shownGrade ? answered.filter((a) => a.n !== shownGrade.n) : answered
  const title = s.kind === 'review' ? 'Повторение' : s.vacancy_title || 'Вакансия удалена'
  const asked: Record<string, number> = {}
  for (const a of s.answers) asked[a.topic] = (asked[a.topic] ?? 0) + 1
  return (
    <Stack maw={900}>
      <PageHeader title={`Подготовка: ${title}`}>
        <Title order={4} lineClamp={1}>Подготовка: {title}</Title>
      </PageHeader>

      <Card withBorder>
        <Group justify="space-between" wrap="nowrap" align="flex-start">
          <Stack gap={2}>
            {s.vacancy_id !== null ? (
              <Anchor component={Link} to={`/vacancies/${s.vacancy_id}`} fw={500}>{title}</Anchor>
            ) : (
              <Text fw={500}>{title}</Text>
            )}
            <Text size="xs" c="dimmed">
              {MODE_LABELS[s.mode]} · {s.model} · ответов {answered.length} из {s.questions}
              {s.avg_score !== null && !hideGrades ? ` · средний балл ${formatScore(s.avg_score)}` : ''}
            </Text>
            <SessionUsage tokens={s.tokens} />
          </Stack>
          <Group gap="xs" wrap="nowrap">
            <Badge variant="light" color={STATUS[s.status].color}>{STATUS[s.status].label}</Badge>
            {active && (
              <Tooltip label="Сессия остаётся открытой: продолжите её из списка в «Подготовке»">
                <Button size="xs" variant="subtle" component={Link} to="/interview">Прервать</Button>
              </Tooltip>
            )}
            {active && (
              <Button size="xs" variant="light" color="gray" leftSection={<IconFlag size={14} />} disabled={busy}
                onClick={() => void run((on, signal) => finishSession(id, on, signal))}>
                Завершить
              </Button>
            )}
          </Group>
        </Group>
        <Box mt="xs">
          <SessionTopics topics={s.topics} asked={asked} review={s.kind === 'review'} onOpen={setTopicOpen} />
        </Box>
      </Card>

      {(s.context.memory || s.context.profile_extra) && (
        <FoldCard title="Память и доп. сведения">
          <Stack gap="xs">
            {s.context.memory && (
              <>
                <Text size="xs" fw={600}>Память</Text>
                <Code block mah={200} style={{ overflow: 'auto', whiteSpace: 'pre-wrap' }}>
                  {s.context.memory}
                </Code>
              </>
            )}
            {s.context.profile_extra && (
              <>
                <Text size="xs" fw={600}>Дополнительные сведения профиля</Text>
                <Code block mah={200} style={{ overflow: 'auto', whiteSpace: 'pre-wrap' }}>
                  {s.context.profile_extra}
                </Code>
              </>
            )}
          </Stack>
        </FoldCard>
      )}

      {past.length > 0 && (
        <Card withBorder>
          <Title order={5} mb="xs">Вопросы</Title>
          <ItemAccordion
            items={past}
            keyOf={(a) => String(a.n)}
            value={openPast}
            onChange={setOpenPast}
            title={(a) => `${a.n}. ${a.topic}${a.subtopic ? ` — ${a.subtopic}` : ''}`}
            summary={(a) => [
              `сложность ${dots(a.difficulty)}`,
              a.answer === null ? 'не знаю' : '',
              hideGrades ? '' : `балл ${formatScore(a.score)}`,
              a.wrong_grade ? 'оценка неверна' : '',
            ].filter(Boolean).join(' · ')}
            actions={() => null}
          >
            {(a) => <AnswerDetail answer={a} hideGrade={hideGrades} />}
          </ItemAccordion>
        </Card>
      )}

      {shownGrade && (
        <Card withBorder>
          <AnswerDetail answer={shownGrade} hideGrade={false} />
          <Group justify="flex-end" mt="sm">
            <Button size="xs" rightSection={<IconArrowRight size={14} />} onClick={() => setShowGradeOf(null)}>
              {current ? 'Дальше' : 'К итогу'}
            </Button>
          </Group>
        </Card>
      )}

      {busy && (
        <Group gap="xs"><Loader size="xs" /><Text size="sm" c="dimmed">{STEP_LABELS[step ?? ''] ?? 'Работаю…'}</Text></Group>
      )}
      {error && (
        <Alert color="red" title="Шаг не выполнен">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{error}</Text>
            {active && (
              <Button size="xs" variant="light" leftSection={<IconRefresh size={14} />} disabled={busy}
                onClick={() => void run((on, signal) => continueSession(id, on, signal))}>
                Повторить
              </Button>
            )}
          </Stack>
        </Alert>
      )}

      {active && current && !shownGrade && s.state === 'waiting' && (
        <QuestionCard key={current.n} question={current} total={s.questions} busy={busy}
          onAnswer={(text) => void run((on, signal) => answerSession(id, { answer: text }, on, signal))}
          onDontKnow={() => void run((on, signal) => answerSession(id, { dont_know: true }, on, signal))} />
      )}

      {!active && !shownGrade && s.summary && <Summary session={s} onTopic={setTopicOpen} />}
      <TopicQuestionsDrawer topic={topicOpen} onClose={() => setTopicOpen(null)} />
    </Stack>
  )
}

function QuestionCard({ question, total, busy, onAnswer, onDontKnow }: {
  question: InterviewAnswer
  total: number
  busy: boolean
  onAnswer: (text: string) => void
  onDontKnow: () => void
}) {
  const [text, setText] = useState('')
  const [mono, setMono] = useState(false)
  const send = () => {
    if (text.trim() && !busy) onAnswer(text)
  }
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between" wrap="nowrap">
          <Group gap={6}>
            <Badge variant="light">{question.topic}</Badge>
            {question.subtopic && <Badge variant="outline" color="gray">{question.subtopic}</Badge>}
            <Tooltip label={`Сложность ${question.difficulty} из 5`}><Text size="sm" c="dimmed">{dots(question.difficulty)}</Text></Tooltip>
          </Group>
          <Text size="xs" c="dimmed">вопрос {question.n} из {total}</Text>
        </Group>
        <Text style={{ whiteSpace: 'pre-wrap' }}>{question.question}</Text>
        <Textarea autosize minRows={4} maxRows={20} placeholder="Ваш ответ" value={text} disabled={busy}
          styles={mono ? { input: { fontFamily: 'var(--mantine-font-family-monospace)' } } : undefined}
          onChange={(e) => setText(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
              e.preventDefault()
              send()
            }
          }} />
        <Group justify="space-between">
          <Switch size="xs" label="Моноширинный шрифт (код)" checked={mono} onChange={(e) => setMono(e.currentTarget.checked)} />
          <Group gap="xs">
            <Text size="xs" c="dimmed">Ctrl+Enter — ответить</Text>
            <Button size="xs" variant="subtle" leftSection={<IconQuestionMark size={14} />} disabled={busy} onClick={onDontKnow}>Не знаю</Button>
            <Button size="xs" leftSection={<IconSend size={14} />} disabled={busy || !text.trim()} onClick={send}>Ответить</Button>
          </Group>
        </Group>
        <QuestionUsage usage={question.usage} />
      </Stack>
    </Card>
  )
}

type SummarySort = 'topic' | 'answers' | 'score' | 'difficulty' | 'dont_know' | 'due'
const SUMMARY_KEYS: Record<SummarySort, (t: InterviewSummaryTopic) => string | number | null> = {
  topic: (t) => t.topic,
  answers: (t) => t.answers,
  score: (t) => t.avg_score,
  difficulty: (t) => t.difficulty,
  dont_know: (t) => t.dont_know,
  due: (t) => (t.due_at ? Date.parse(t.due_at) : null),
}

/** The session's end: by topic — answers, the mean score, the difficulty reached, the next review. */
function Summary({ session, onTopic }: { session: InterviewSession; onTopic: (topic: string) => void }) {
  const [sort, setSort] = useState<ColumnSort<SummarySort>>({ by: 'score', dir: 'asc' })
  const rows = sortRows(session.summary?.topics ?? [], sort, SUMMARY_KEYS)
  const h = (by: SummarySort, label: string, kind: 'text' | 'number') => (
    <Header sort={sort} setSort={setSort} by={by} label={label} kind={kind} />
  )
  return (
    <Card withBorder>
      <Title order={5} mb={4}>Итог</Title>
      {session.summary?.reason && <Text size="xs" c="dimmed" mb="xs">Сессия {session.summary.reason}.</Text>}
      {rows.length === 0 ? (
        <Text size="sm" c="dimmed">Ответов нет — статистика тем не изменилась.</Text>
      ) : (
        <Table.ScrollContainer minWidth={560}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                {h('topic', 'Тема', 'text')}
                {h('answers', 'Вопросов', 'number')}
                {h('score', 'Средний балл', 'number')}
                {h('difficulty', 'Сложность', 'number')}
                {h('dont_know', '«Не знаю»', 'number')}
                {h('due', 'Повторить', 'number')}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((t) => (
                <Table.Tr key={t.topic} style={{ cursor: 'pointer' }} onClick={() => onTopic(t.topic)}>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap">
                      <Text size="sm">{t.topic}</Text>
                      {t.unlearned && (
                        <Tooltip label="Больше половины ответов — «Не знаю»: тему стоит изучить, а не повторять">
                          <Badge size="xs" color="orange" variant="light">не изучено</Badge>
                        </Tooltip>
                      )}
                    </Group>
                  </Table.Td>
                  <Table.Td ta="right">{t.answers}</Table.Td>
                  <Table.Td ta="right"><Badge size="sm" color={scoreColor(t.avg_score)} variant="light">{formatScore(t.avg_score)}</Badge></Table.Td>
                  <Table.Td ta="right"><Text size="sm" c="dimmed">{dots(t.difficulty)}</Text></Table.Td>
                  <Table.Td ta="right">{t.dont_know || '—'}</Table.Td>
                  <Table.Td ta="right">{formatDay(t.due_at)}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Card>
  )
}
