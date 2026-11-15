import { ActionIcon, Alert, Anchor, Badge, Button, Card, Checkbox, Group, Table, Tabs, Text, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconRepeat, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { useDeleteSession, useInterviewSessions, useInterviewStatus, useInterviewTopics } from '../api/interview'
import type { InterviewSessionSummary, InterviewTopic } from '../api/types'
import { Header } from '../components/interview/SortTable'
import { StartSessionModal } from '../components/interview/StartSessionModal'
import { TopicBadgesCell } from '../components/interview/TopicBadges'
import { TopicQuestionsDrawer } from '../components/interview/TopicQuestionsDrawer'
import { PageHeader } from '../components/PageHeader'
import { formatDate, formatDay } from '../lib/format'
import { dots, formatMs, formatScore, formatTokens, MODE_LABELS, scoreColor, sortRows, STATUS, usageTotal } from '../lib/interview'
import type { ColumnSort } from '../lib/tableSort'
import { QueryStatus } from '../components/QueryStatus'

/** «Подготовка» (spec 026 §8.2): the review plan of the topics and the sessions. */
export function InterviewPage() {
  const status = useInterviewStatus()
  const [tab, setTab] = useState<string | null>('plan')
  const [review, setReview] = useState(false)
  const due = status.data?.due_topics ?? 0
  return (
    <>
      <PageHeader>Подготовка к собеседованиям</PageHeader>
      {status.data && !status.data.available && (
        <Alert color="yellow" title="Подготовка недоступна" mb="md" maw={1120}>{status.data.reason}</Alert>
      )}
      <Tabs value={tab} onChange={setTab} maw={1120}>
        <Tabs.List mb="md">
          <Tabs.Tab value="plan">План повторения{due ? ` (${due})` : ''}</Tabs.Tab>
          <Tabs.Tab value="sessions">Сессии</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="plan">
          <ReviewPlan due={due} canStart={!!status.data?.available} onReview={() => setReview(true)} />
        </Tabs.Panel>
        <Tabs.Panel value="sessions">
          <Sessions />
        </Tabs.Panel>
      </Tabs>
      <StartSessionModal vacancyId={null} opened={review} onClose={() => setReview(false)} />
    </>
  )
}

type TopicSort = 'topic' | 'answers' | 'score' | 'weakness' | 'box' | 'due'
const TOPIC_KEYS: Record<TopicSort, (t: InterviewTopic) => string | number | null> = {
  topic: (t) => t.topic,
  answers: (t) => t.answers,
  score: (t) => t.avg_score,
  weakness: (t) => t.weakness,
  box: (t) => t.box,
  due: (t) => Date.parse(t.due_at),
}

function ReviewPlan({ due, canStart, onReview }: { due: number; canStart: boolean; onReview: () => void }) {
  const topics = useInterviewTopics()
  const [sort, setSort] = useState<ColumnSort<TopicSort>>({ by: 'due', dir: 'asc' })
  const [weakOnly, setWeakOnly] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const all = topics.data ?? []
  const rows = sortRows(weakOnly ? all.filter((t) => t.weak) : all, sort, TOPIC_KEYS)
  const h = (by: TopicSort, label: string, kind: 'text' | 'number') => <Header sort={sort} setSort={setSort} by={by} label={label} kind={kind} />
  return (
    <Card withBorder>
      <Group justify="space-between" mb="sm">
        <Checkbox size="xs" label="Только слабые темы" checked={weakOnly} onChange={(e) => setWeakOnly(e.currentTarget.checked)} />
        <Button size="xs" leftSection={<IconRepeat size={14} />} disabled={!due || !canStart} onClick={onReview}>
          {due ? `Повторить темы: ${due}` : 'Повторять пока нечего'}
        </Button>
      </Group>
      {topics.data === undefined ? (
        <QueryStatus query={topics} size="sm" py="md" />
      ) : all.length === 0 ? (
        <Text size="sm" c="dimmed">
          Тем пока нет: они появятся после первой завершённой сессии. Начните её со страницы вакансии — кнопка «Подготовиться к собеседованию».
        </Text>
      ) : (
        <Table.ScrollContainer minWidth={640}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                {h('topic', 'Тема', 'text')}
                {h('answers', 'Ответов', 'number')}
                {h('score', 'Средний балл', 'number')}
                {h('weakness', 'Слабость', 'number')}
                {h('box', 'Ящик', 'number')}
                {h('due', 'Повторить', 'number')}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((t) => (
                <Table.Tr key={t.topic} style={{ cursor: 'pointer' }} onClick={() => setOpen(t.topic)}>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap">
                      <Text size="sm">{t.topic}</Text>
                      {t.weak && <Badge size="xs" color="orange" variant="light">слабая</Badge>}
                      {t.unlearned && (
                        <Tooltip label="Больше половины ответов — «Не знаю»: тему стоит изучить, а не повторять">
                          <Badge size="xs" color="red" variant="light">не изучено</Badge>
                        </Tooltip>
                      )}
                    </Group>
                  </Table.Td>
                  <Table.Td ta="right">{t.answers}{t.dont_know ? <Text span size="xs" c="dimmed"> ({t.dont_know} не знаю)</Text> : null}</Table.Td>
                  <Table.Td ta="right"><Badge size="sm" variant="light" color={scoreColor(t.avg_score)}>{formatScore(t.avg_score)}</Badge></Table.Td>
                  <Table.Td ta="right">{Math.round(t.weakness * 100)} %</Table.Td>
                  <Table.Td ta="right">
                    <Tooltip label={`Сложность для повторения ${t.last_difficulty} из 5`}><Text span size="sm">{t.box} <Text span size="xs" c="dimmed">{dots(t.last_difficulty)}</Text></Text></Tooltip>
                  </Table.Td>
                  <Table.Td ta="right">
                    <Text size="sm" c={t.due ? 'blue' : undefined} fw={t.due ? 600 : undefined}>{t.due ? 'пора' : formatDay(t.due_at)}</Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      <TopicQuestionsDrawer topic={open} onClose={() => setOpen(null)} />
    </Card>
  )
}

type SessionSort = 'date' | 'vacancy' | 'topics' | 'mode' | 'answered' | 'score' | 'tokens' | 'time' | 'status'
const SESSION_KEYS: Record<SessionSort, (s: InterviewSessionSummary) => string | number | null> = {
  date: (s) => Date.parse(s.created_at),
  vacancy: (s) => (s.kind === 'review' ? 'Повторение' : s.vacancy_title),
  topics: (s) => s.topics.length,
  mode: (s) => MODE_LABELS[s.mode],
  answered: (s) => s.answered,
  score: (s) => s.avg_score,
  tokens: (s) => (Object.keys(s.tokens).length ? usageTotal(s.tokens).input + usageTotal(s.tokens).output : null),
  time: (s) => usageTotal(s.tokens).ms,
  status: (s) => STATUS[s.status].label,
}

function Sessions() {
  const sessions = useInterviewSessions()
  const remove = useDeleteSession()
  const navigate = useNavigate()
  const [sort, setSort] = useState<ColumnSort<SessionSort>>({ by: 'date', dir: 'desc' })
  const rows = sortRows(sessions.data ?? [], sort, SESSION_KEYS)
  const h = (by: SessionSort, label: string, kind: 'text' | 'number') => <Header sort={sort} setSort={setSort} by={by} label={label} kind={kind} />
  const confirmDelete = (s: InterviewSessionSummary) =>
    modals.openConfirmModal({
      title: 'Удалить сессию?',
      children: <Text size="sm">Её ответы уйдут из статистики тем, план повторения пересчитается.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(s.id),
    })
  return (
    <Card withBorder>
      {sessions.data === undefined ? (
        <QueryStatus query={sessions} size="sm" py="md" />
      ) : rows.length === 0 ? (
        <Text size="sm" c="dimmed">Сессий пока нет.</Text>
      ) : (
        <Table.ScrollContainer minWidth={1080}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                {h('date', 'Дата', 'number')}
                {h('vacancy', 'Вакансия', 'text')}
                {h('topics', 'Темы', 'number')}
                {h('mode', 'Режим', 'text')}
                {h('answered', 'Ответов', 'number')}
                {h('score', 'Средний балл', 'number')}
                {h('tokens', 'Токены', 'number')}
                {h('time', 'Время LLM', 'number')}
                {h('status', 'Статус', 'text')}
                <Table.Th w={40} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((s) => {
                const hide = s.mode === 'exam' && s.status === 'active'
                return (
                  <Table.Tr key={s.id} style={{ cursor: 'pointer' }} onClick={() => navigate(`/interview/${s.id}`)}>
                    <Table.Td><Text size="sm">{formatDate(s.created_at)}</Text></Table.Td>
                    <Table.Td maw={300}>
                      {s.kind === 'review' ? (
                        <Text size="sm" c="dimmed">Повторение</Text>
                      ) : s.vacancy_id !== null ? (
                        <Tooltip label={s.vacancy_title} openDelay={400}>
                          <Anchor size="sm" component={Link} to={`/vacancies/${s.vacancy_id}`} onClick={(e) => e.stopPropagation()} lineClamp={1}>
                            {s.vacancy_title}
                          </Anchor>
                        </Tooltip>
                      ) : (
                        <Tooltip label={s.vacancy_title || 'Вакансия удалена'} openDelay={400}>
                          <Text size="sm" lineClamp={1}>{s.vacancy_title || 'Вакансия удалена'}</Text>
                        </Tooltip>
                      )}
                    </Table.Td>
                    <Table.Td miw={220}><TopicBadgesCell topics={s.topics} /></Table.Td>
                    <Table.Td><Text size="sm">{MODE_LABELS[s.mode]}</Text></Table.Td>
                    <Table.Td ta="right">{s.answered} из {s.questions}</Table.Td>
                    <Table.Td ta="right">
                      {hide ? <Text span size="xs" c="dimmed">после завершения</Text> : (
                        <Badge size="sm" variant="light" color={scoreColor(s.avg_score)}>{formatScore(s.avg_score)}</Badge>
                      )}
                    </Table.Td>
                    <Table.Td ta="right"><TokensCell session={s} /></Table.Td>
                    <Table.Td ta="right"><Text size="sm">{formatTime(s)}</Text></Table.Td>
                    <Table.Td><Badge size="sm" variant="light" color={STATUS[s.status].color}>{STATUS[s.status].label}</Badge></Table.Td>
                    <Table.Td>
                      <ActionIcon variant="subtle" color="red" aria-label="Удалить сессию"
                        onClick={(e) => {
                          e.stopPropagation()
                          confirmDelete(s)
                        }}>
                        <IconTrash size={14} />
                      </ActionIcon>
                    </Table.Td>
                  </Table.Tr>
                )
              })}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Card>
  )
}

/** The session's tokens, in + out (spec 026 §8.2); in / out — on hover. */
function TokensCell({ session }: { session: InterviewSessionSummary }) {
  if (Object.keys(session.tokens).length === 0) return <Text size="sm" c="dimmed">—</Text>
  const total = usageTotal(session.tokens)
  return (
    <Tooltip label={`вход / выход: ${formatTokens(total.input)} / ${formatTokens(total.output)}`}>
      <Text size="sm">{formatTokens(total.input + total.output)}</Text>
    </Tooltip>
  )
}

function formatTime(session: InterviewSessionSummary): string {
  const ms = usageTotal(session.tokens).ms
  return ms === null ? '—' : formatMs(ms)
}
