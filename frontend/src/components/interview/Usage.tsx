import { Table, Text, Tooltip } from '@mantine/core'

import { formatMs, formatTokens, type Usage, USAGE_STEP_LABELS, usageTotal } from '../../lib/interview'

const STEPS = ['ask', 'grade', 'dont_know']
const ordered = (usage: Record<string, Usage>) =>
  Object.entries(usage).sort(([a], [b]) => STEPS.indexOf(a) - STEPS.indexOf(b))

function Step({ step, usage }: { step: string; usage: Usage }) {
  const text = `${USAGE_STEP_LABELS[step] ?? step}: ${formatTokens(usage.input)} / ${formatTokens(usage.output)} ток.`
    + (usage.ms !== undefined ? ` · ${formatMs(usage.ms)}` : '')
  if (!usage.tries || usage.tries <= 1) return <>{text}</>
  return (
    <Tooltip label={`Вызовов модели: ${usage.tries} — ответ не по схеме спрашивался снова`}>
      <Text span inherit style={{ textDecoration: 'underline dotted' }}>{text}</Text>
    </Tooltip>
  )
}

/** A question's usage (spec 026 §7.1, §8.1): «Вопрос: 2 310 / 150 ток. · 3,2 с · Оценка: …». */
export function QuestionUsage({ usage }: { usage: Record<string, Usage> | null }) {
  if (!usage || Object.keys(usage).length === 0) return null
  return (
    <Text size="xs" c="dimmed">
      {ordered(usage).map(([step, u], i) => (
        <span key={step}>{i > 0 && ' · '}<Step step={step} usage={u} /></span>
      ))}
    </Text>
  )
}

/** The session's usage (§8.1): «Токены: 54 300 / 8 100 · LLM: 2 мин 10 с», by step on hover. */
export function SessionUsage({ tokens }: { tokens: Record<string, Usage> }) {
  if (Object.keys(tokens).length === 0) return null
  const total = usageTotal(tokens)
  const table = (
    <Table withRowBorders={false} verticalSpacing={2} horizontalSpacing="xs" fz="xs" styles={{ th: { color: 'inherit' } }}>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Шаг</Table.Th>
          <Table.Th ta="right">Вызовов</Table.Th>
          <Table.Th ta="right">Вход</Table.Th>
          <Table.Th ta="right">Выход</Table.Th>
          <Table.Th ta="right">Время</Table.Th>
          <Table.Th ta="right">На вызов</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {ordered(tokens).map(([step, u]) => (
          <Table.Tr key={step}>
            <Table.Td>{USAGE_STEP_LABELS[step] ?? step}</Table.Td>
            <Table.Td ta="right">{u.tries ?? '—'}</Table.Td>
            <Table.Td ta="right">{formatTokens(u.input)}</Table.Td>
            <Table.Td ta="right">{formatTokens(u.output)}</Table.Td>
            <Table.Td ta="right">{u.ms !== undefined ? formatMs(u.ms) : '—'}</Table.Td>
            <Table.Td ta="right">{u.ms !== undefined && u.tries ? formatMs(Math.round(u.ms / u.tries)) : '—'}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  )
  return (
    <Tooltip label={table} multiline>
      <Text size="xs" c="dimmed" style={{ cursor: 'help' }}>
        Токены: {formatTokens(total.input)} / {formatTokens(total.output)}
        {total.ms !== null ? ` · LLM: ${formatMs(total.ms)}` : ''}
      </Text>
    </Tooltip>
  )
}
