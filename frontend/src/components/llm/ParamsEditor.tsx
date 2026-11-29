import { ActionIcon, Autocomplete, Button, Group, Stack, Text, TextInput, Tooltip } from '@mantine/core'
import { IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useState } from 'react'

import { formatValue, parseValue } from '../../lib/llm'

interface Row {
  key: string
  text: string
}

const rowsOf = (params: Record<string, unknown>): Row[] => Object.entries(params).map(([key, v]) => ({ key, text: formatValue(v) }))

const paramsOf = (rows: Row[]): Record<string, unknown> =>
  Object.fromEntries(rows.filter((r) => r.key.trim()).map((r) => [r.key.trim(), parseValue(r.text)]))

/** Request-body parameters as key–value rows, with the protocol's known keys as hints
 * (spec 015 §2.3, 055 §4.2). A value is a number, true/false, null (not sent), JSON or a string. */
export function ParamsEditor({ value, onChange, known, label = 'Параметры запроса', emptyText }: {
  value: Record<string, unknown>
  onChange: (v: Record<string, unknown>) => void
  known: string[]
  label?: string
  emptyText?: string
}) {
  const [rows, setRows] = useState<Row[]>(() => rowsOf(value))
  // Reset from outside (another command, «Сбросить»): take the new value.
  useEffect(() => {
    if (JSON.stringify(paramsOf(rows)) !== JSON.stringify(value)) setRows(rowsOf(value))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only an outside change resets the rows
  }, [JSON.stringify(value)])
  const update = (next: Row[]) => {
    setRows(next)
    onChange(paramsOf(next))
  }
  const used = new Set(rows.map((r) => r.key))
  return (
    <Stack gap={6}>
      <Text size="sm" fw={500}>{label}</Text>
      {rows.length === 0 && <Text size="xs" c="dimmed">{emptyText ?? 'Нет — работают умолчания провайдера.'}</Text>}
      {rows.map((row, i) => (
        <Group key={i} gap="xs" wrap="nowrap" align="flex-start">
          <Autocomplete size="xs" w={220} placeholder="имя" value={row.key} data={known.filter((k) => !used.has(k) || k === row.key)}
            onChange={(key) => update(rows.map((r, j) => (j === i ? { ...r, key } : r)))} />
          <TextInput size="xs" style={{ flex: 1 }} placeholder="значение: 0.7, low, true, null, {…}" value={row.text}
            onChange={(e) => update(rows.map((r, j) => (j === i ? { ...r, text: e.currentTarget.value } : r)))} />
          <Tooltip label="Убрать">
            <ActionIcon size="md" variant="subtle" color="gray" onClick={() => update(rows.filter((_, j) => j !== i))}>
              <IconTrash size={14} />
            </ActionIcon>
          </Tooltip>
        </Group>
      ))}
      <Group gap="xs">
        <Button size="compact-xs" variant="subtle" leftSection={<IconPlus size={12} />} onClick={() => setRows([...rows, { key: '', text: '' }])}>
          Параметр
        </Button>
        <Text size="xs" c="dimmed">Имена — как в API провайдера; отправляются как есть, null — не отправлять.</Text>
      </Group>
    </Stack>
  )
}
