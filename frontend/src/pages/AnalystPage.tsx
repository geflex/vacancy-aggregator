import { Alert, Anchor, Badge, Box, Button, Card, Checkbox, Collapse, Divider, Group, Loader, Select, Stack, Table, Text, Textarea, Title, UnstyledButton } from '@mantine/core'
import { useQueryClient } from '@tanstack/react-query'
import { IconChevronDown, IconChevronRight, IconPlayerStop, IconRefresh, IconSend } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { analystKeys, stopAnalystRun, streamAnalyst, useAnalystRun, useAnalystRuns, useAnalystStatus, useMarkRun } from '../api/analyst'
import { ApiError } from '../api/client'
import type { AnalystAttempt, AnalystLookup, AnalystResult } from '../api/types'
import { SqlCode } from '../components/analyst/SqlCode'
import { PageHeader } from '../components/PageHeader'
import { applyEvent, plural, RUN_STATUS, type RunView, runLine, runSteps, startView, STEP_LABELS, viewOf } from '../lib/analyst'
import { formatDate } from '../lib/format'

const HISTORY_PAGE = 30
const EXAMPLE = 'Например: какие навыки чаще всего просят в Python-вакансиях с зарплатой от 300 тыс. ₽ в месяц?'

/** «Аналитик» (spec 025 §7.1): a question in plain language → the agent's attempts, an answer,
 * the result table and the SQL; the journal of past questions. */
export function AnalystPage() {
  const status = useAnalystStatus()
  const qc = useQueryClient()
  const [question, setQuestion] = useState('')
  const [chosenCommand, setCommand] = useState<string | null>(null)
  const [live, setLive] = useState<RunView | null>(null)
  const [openId, setOpenId] = useState<number | null>(null)
  const [historyLimit, setHistoryLimit] = useState(HISTORY_PAGE)
  const abort = useRef<AbortController | null>(null)
  const saved = useAnalystRun(openId)
  const command = chosenCommand ?? status.data?.default_command ?? null

  useEffect(() => () => abort.current?.abort(), [])

  const running = live?.status === 'running'
  const ask = async (text: string) => {
    const q = text.trim()
    if (!q || running) return
    const controller = new AbortController()
    abort.current = controller
    let view = startView(q)
    setOpenId(null)
    setLive(view)
    try {
      await streamAnalyst(q, command, (e) => {
        view = applyEvent(view, e)
        setLive(view)
      }, controller.signal)
    } catch (err) {
      if (controller.signal.aborted) view = { ...view, status: 'stopped', step: null }
      else view = { ...view, status: 'error', step: null, error: err instanceof ApiError ? err.message : String(err) }
      setLive(view)
    } finally {
      abort.current = null
      qc.invalidateQueries({ queryKey: analystKeys.runs })
      if (view.id !== null) {
        qc.invalidateQueries({ queryKey: analystKeys.run(view.id) })
        setOpenId(view.id)
      }
    }
  }
  const stop = () => {
    if (live?.id) void stopAnalystRun(live.id)
    abort.current?.abort()
  }
  const open = (id: number) => {
    if (running) return
    setLive(null)
    setOpenId(id)
  }

  // a finished run is shown as saved once it is loaded: the journal is the source of truth
  const fromJournal = saved.data && saved.data.id === openId ? viewOf(saved.data) : null
  const shown = live && (running || !fromJournal || live.id !== fromJournal.id) ? live : fromJournal
  const unavailable = status.data && !status.data.available
  return (
    <Stack maw={1120}>
      <PageHeader>Аналитик</PageHeader>
      {unavailable && <Alert color="yellow" title="Аналитик выключен">{status.data!.reason}</Alert>}

      <Card withBorder>
        <Stack gap="xs">
          <Textarea autosize minRows={2} maxRows={8} placeholder={EXAMPLE} value={question} disabled={!!unavailable}
            onChange={(e) => setQuestion(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                void ask(question)
              }
            }} />
          <Group justify="space-between">
            <Select size="xs" w={260} allowDeselect={false} aria-label="Команда аналитика" value={command} onChange={setCommand}
              data={(status.data?.commands ?? []).map((c) => ({ value: c.id, label: c.title }))} disabled={running} />
            <Group gap="xs">
              <Text size="xs" c="dimmed">Enter — спросить, Shift+Enter — новая строка</Text>
              {running ? (
                <Button size="xs" color="red" variant="light" leftSection={<IconPlayerStop size={14} />} onClick={stop}>Остановить</Button>
              ) : (
                <Button size="xs" leftSection={<IconSend size={14} />} disabled={!question.trim() || !!unavailable} onClick={() => void ask(question)}>Спросить</Button>
              )}
            </Group>
          </Group>
        </Stack>
      </Card>

      {shown && <RunCard view={shown} canAsk={!unavailable} onAgain={(q) => { setQuestion(q); void ask(q) }} />}
      {!shown && openId !== null && saved.isPending && <Group justify="center"><Loader size="sm" /></Group>}

      <History limit={historyLimit} onMore={() => setHistoryLimit(historyLimit + HISTORY_PAGE)} openId={shown?.id ?? null} onOpen={open} />
    </Stack>
  )
}

function RunCard({ view, canAsk, onAgain }: { view: RunView; canAsk: boolean; onAgain: (question: string) => void }) {
  const running = view.status === 'running'
  const [stepsOpen, setStepsOpen] = useState(false)
  const mark = useMarkRun()
  const wrong = mark.isPending && mark.variables?.id === view.id ? mark.variables.wrong : view.wrong
  const steps = running || stepsOpen
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between" align="flex-start" wrap="nowrap">
          <Text fw={500}>{view.question}</Text>
          {!running && <Badge variant="light" color={RUN_STATUS[view.status].color}>{RUN_STATUS[view.status].label}</Badge>}
        </Group>

        {view.attempts.length + view.lookups.length > 0 && !running && (
          <UnstyledButton onClick={() => setStepsOpen(!stepsOpen)}>
            <Group gap={4}>
              {stepsOpen ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
              <Text size="xs" c="dimmed">{runLine(view)}</Text>
            </Group>
          </UnstyledButton>
        )}
        <Collapse expanded={steps}>
          <Stack gap="xs">
            {runSteps(view).map((s) => s.kind === 'lookup'
              ? <LookupRow key={`l${s.lookup.n}`} lookup={s.lookup} />
              : <AttemptRow key={`a${s.attempt.n}`} attempt={s.attempt} />)}
          </Stack>
        </Collapse>
        {running && (
          <Group gap="xs">
            <Loader size="xs" />
            <Text size="sm" c="dimmed">{STEP_LABELS[view.step ?? ''] ?? 'Начинаю…'}</Text>
          </Group>
        )}

        {view.error && <Alert color="red" title="Ошибка">{view.error}</Alert>}
        {view.noAnswer && <Alert color="yellow" title="Ответа нет">{view.noAnswer}</Alert>}
        {view.answer && <Text style={{ whiteSpace: 'pre-wrap' }}>{view.answer}</Text>}
        {view.result && (view.answer || view.noAnswer) && <ResultTable result={view.result} />}
        {view.sql && !running && (
          <Stack gap={4}>
            <Text size="xs" c="dimmed">Итоговый запрос</Text>
            <SqlCode sql={view.sql} />
          </Stack>
        )}

        {!running && view.id !== null && (
          <>
            <Divider />
            <Group justify="space-between">
              <Checkbox size="xs" label="Неверный ответ — кандидат в eval-набор" checked={wrong}
                onChange={(e) => mark.mutate({ id: view.id!, wrong: e.currentTarget.checked })} />
              <Button size="xs" variant="subtle" disabled={!canAsk} leftSection={<IconRefresh size={14} />} onClick={() => onAgain(view.question)}>Спросить снова</Button>
            </Group>
          </>
        )}
      </Stack>
    </Card>
  )
}

const DICTIONARIES: Record<string, string> = {
  sources: 'источники',
  places: 'места',
  skills: 'навыки',
  specializations: 'специализации',
  companies: 'компании',
  tags: 'теги',
  platform_fields: 'поля площадок',
}

/** A lookup in a dictionary (spec 025 §4.2): what was asked, how many found; the values on click. */
function LookupRow({ lookup }: { lookup: AnalystLookup }) {
  const [open, setOpen] = useState(false)
  const asked = lookup.query.trim() ? `«${lookup.query}»` : 'самые частые'
  const found = lookup.total ?? 0
  const outcome = lookup.error ?? (found ? `${found} ${plural(found, 'значение', 'значения', 'значений')}` : 'ничего не найдено')
  const more = lookup.total !== null && lookup.total > lookup.rows.length ? `\n… ещё ${lookup.total - lookup.rows.length}` : ''
  const table = [lookup.columns.join(' | '), ...lookup.rows.map((r) => r.map((v) => (v === null ? '—' : String(v))).join(' | '))]
  return (
    <Stack gap={4}>
      <UnstyledButton onClick={() => setOpen(!open)} disabled={!lookup.rows.length}>
        <Group gap={4} wrap="nowrap">
          {lookup.rows.length > 0 && (open ? <IconChevronDown size={12} /> : <IconChevronRight size={12} />)}
          <Text size="xs" fw={500}>
            Поиск: {DICTIONARIES[lookup.dictionary] ?? lookup.dictionary} {asked}
            <Text span size="xs" c={lookup.error ? 'red' : 'dimmed'} fw={400}> → {outcome}</Text>
          </Text>
        </Group>
      </UnstyledButton>
      <Collapse expanded={open}>
        <Text size="xs" c="dimmed" ff="monospace" style={{ whiteSpace: 'pre-wrap' }}>{table.join('\n') + more}</Text>
      </Collapse>
    </Stack>
  )
}

function AttemptRow({ attempt }: { attempt: AnalystAttempt }) {
  return (
    <Stack gap={4}>
      <Text size="xs" fw={500}>Попытка {attempt.n}{attempt.reasoning && <Text span size="xs" c="dimmed" fw={400}> — {attempt.reasoning}</Text>}</Text>
      {attempt.sql && <SqlCode sql={attempt.sql} />}
      {attempt.error ? (
        <Text size="xs" c="red" style={{ whiteSpace: 'pre-wrap' }}>{attempt.error}</Text>
      ) : (
        <Text size="xs" c="dimmed">→ {attempt.rows} {plural(attempt.rows ?? 0, 'строка', 'строки', 'строк')}{attempt.empty ? ' — результат пуст, пробую иначе' : ''}</Text>
      )}
    </Stack>
  )
}

const VACANCY_COLUMNS = new Set(['id', 'vacancy_id'])

function Cell({ column, value }: { column: string; value: unknown }) {
  if (value === null || value === undefined) return <Text span size="sm" c="dimmed">—</Text>
  if (VACANCY_COLUMNS.has(column) && typeof value === 'number') {
    return <Anchor size="sm" component={Link} to={`/vacancies/${value}`}>{value}</Anchor>
  }
  const text = typeof value === 'object' ? JSON.stringify(value) : String(value)
  if (column === 'url' && /^https?:\/\//.test(text)) {
    return <Anchor size="sm" href={text} target="_blank" rel="noreferrer" lineClamp={1}>{text}</Anchor>
  }
  return <Text span size="sm" lineClamp={3}>{text}</Text>
}

function ResultTable({ result }: { result: AnalystResult }) {
  if (!result.rows.length) return <Text size="sm" c="dimmed">Запрос вернул 0 строк.</Text>
  return (
    <Stack gap={4}>
      <Table.ScrollContainer minWidth={400} maxHeight={480}>
        <Table striped highlightOnHover verticalSpacing={4} stickyHeader>
          <Table.Thead>
            <Table.Tr>{result.columns.map((c, i) => <Table.Th key={i}>{c}</Table.Th>)}</Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {result.rows.map((row, i) => (
              <Table.Tr key={i}>
                {row.map((v, j) => <Table.Td key={j}><Cell column={result.columns[j]} value={v} /></Table.Td>)}
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      <Text size="xs" c="dimmed">
        {result.rows.length} {plural(result.rows.length, 'строка', 'строки', 'строк')}{result.truncated ? ' — показаны первые, остальные отброшены лимитом' : ''}
      </Text>
    </Stack>
  )
}

function History({ limit, onMore, openId, onOpen }: { limit: number; onMore: () => void; openId: number | null; onOpen: (id: number) => void }) {
  const runs = useAnalystRuns(limit)
  const items = runs.data?.items ?? []
  if (!items.length) return null
  return (
    <Card withBorder>
      <Title order={5} mb="xs">История</Title>
      <Stack gap={0}>
        {items.map((r, i) => (
          <Box key={r.id}>
            {i > 0 && <Divider />}
            <UnstyledButton w="100%" py={6} px={4} onClick={() => onOpen(r.id)}
              style={{ borderRadius: 'var(--mantine-radius-sm)', background: r.id === openId ? 'var(--mantine-color-default-hover)' : undefined }}>
              <Group justify="space-between" wrap="nowrap" gap="sm">
                <Text size="sm" truncate>{r.question}</Text>
                <Group gap={6} wrap="nowrap" style={{ flexShrink: 0 }}>
                  {r.wrong && <Badge size="xs" color="red" variant="outline">неверно</Badge>}
                  <Badge size="xs" variant="light" color={RUN_STATUS[r.status].color}>{RUN_STATUS[r.status].label}</Badge>
                  <Text size="xs" c="dimmed">{formatDate(r.created_at)}</Text>
                </Group>
              </Group>
            </UnstyledButton>
          </Box>
        ))}
      </Stack>
      {runs.data?.next_before !== null && runs.data?.next_before !== undefined && (
        <Group justify="center" mt="xs"><Button size="xs" variant="subtle" onClick={onMore}>Ещё</Button></Group>
      )}
    </Card>
  )
}
