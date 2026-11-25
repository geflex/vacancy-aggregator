import { Alert, Anchor, Button, Checkbox, Group, Loader, Modal, Select, Stack, Table, Text, Tooltip } from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconRefresh } from '@tabler/icons-react'
import { useEffect, useEffectEvent, useState } from 'react'
import { Link } from 'react-router'

import { useApplyMetadataFill, useFillMetadata, useFields } from '../api/hooks'
import { useLlmConfig } from '../api/llm'
import type { FillField, FillResult } from '../api/types'
import { formatValue } from '../lib/format'

const ORIGINS: Record<string, string> = {
  platform: 'площадка',
  extracted: 'из текста',
  llm: 'дозаполнено',
}

function shown(field: string, value: unknown): string {
  return value == null || value === '' ? 'не задано' : formatValue(field, value)
}

/** One proposal: the checkbox, «было → стало» and why (spec 047 §3.2, §8.2). */
function Row({ item, label, checked, disabled, onToggle }: {
  item: FillField
  label: string
  checked: boolean
  disabled: boolean
  onToggle: (on: boolean) => void
}) {
  const origin = item.before_origin ? ORIGINS[item.before_origin] ?? item.before_origin : null
  return (
    <Table.Tr>
      <Table.Td w={32}><Checkbox size="xs" checked={checked} disabled={disabled} onChange={(e) => onToggle(e.currentTarget.checked)} /></Table.Td>
      <Table.Td>
        <Text size="sm">{label}</Text>
        {origin && <Text size="xs" c="dimmed">{origin}</Text>}
      </Table.Td>
      <Table.Td style={{ overflowWrap: 'anywhere' }}><Text size="sm" c="dimmed">{shown(item.field, item.before)}</Text></Table.Td>
      <Table.Td style={{ overflowWrap: 'anywhere' }}><Text size="sm" fw={500}>{shown(item.field, item.after)}</Text></Table.Td>
      <Table.Td style={{ maxWidth: 220 }}>
        {item.reason && (
          <Tooltip label={item.reason} multiline maw={320}>
            <Text size="xs" c="dimmed" lineClamp={2}>{item.reason}</Text>
          </Tooltip>
        )}
      </Table.Td>
    </Table.Tr>
  )
}

/** The fill dialog: the preset, the diff with checkboxes and «Применить выбранное» (spec 047 §8.2). */
export function MetadataFillModal({ opened, onClose, vacancyId, presetId, onPreset }: {
  opened: boolean
  onClose: () => void
  vacancyId: number
  presetId: string | null
  onPreset: (id: string | null) => void
}) {
  const llm = useLlmConfig()
  const fields = useFields()
  const fill = useFillMetadata(vacancyId)
  const apply = useApplyMetadataFill(vacancyId)
  const [result, setResult] = useState<FillResult | null>(null)
  const [checked, setChecked] = useState<Set<string>>(new Set())
  const presets = llm.data?.metadata_presets ?? []
  const preset = presetId ?? llm.data?.default_metadata_preset ?? presets[0]?.id ?? null
  const loading = fill.isPending

  const request = (fresh: boolean) => {
    if (fresh) {
      setResult(null)
      setChecked(new Set())
    }
    fill.mutate(preset, {
      onSuccess: (data) => {
        setResult(data)
        setChecked(new Set(data.fields.map((f) => f.field)))
      },
    })
  }
  // Opening the dialog starts the call with the chosen preset (spec §3.1 p.3).
  const start = useEffectEvent(() => request(true))
  useEffect(() => {
    if (opened) start()
  }, [opened])

  const label = (name: string) => fields.data?.find((f) => f.name === name)?.label ?? name
  const toggle = (name: string, on: boolean) =>
    setChecked((current) => {
      const next = new Set(current)
      if (on) next.add(name)
      else next.delete(name)
      return next
    })
  const applyChosen = () => {
    if (!result) return
    const values = Object.fromEntries(result.fields.filter((f) => checked.has(f.field)).map((f) => [f.field, f.after]))
    apply.mutate(values, {
      onSuccess: (data) => {
        const extra = [
          ...(data.skipped_manual.length ? [`пропущено: ручная правка — ${data.skipped_manual.map(label).join(', ')}`] : []),
          ...data.warnings,
        ]
        notifications.show({
          message: `Применено полей: ${data.applied.length}${extra.length ? `. ${extra.join('. ')}` : ''}`,
          color: extra.length ? 'yellow' : undefined,
        })
        onClose()
      },
    })
  }
  const offered = result?.fields.length ?? 0

  return (
    <Modal opened={opened} onClose={onClose} title="Дозаполнить метаданные" size="lg" centered>
      <Stack gap="sm">
        <Group gap="xs" align="flex-end">
          <Select size="xs" label="Пресет" w={260} data={presets.map((p) => ({ value: p.id, label: p.name || p.id }))}
            value={preset} onChange={onPreset} allowDeselect={false} disabled={loading || presets.length === 0} />
          <Button size="xs" variant="light" leftSection={<IconRefresh size={14} />} loading={loading} disabled={!preset}
            onClick={() => request(false)}>Запустить ещё раз</Button>
          {loading && <Group gap={6} mb={4}><Loader size="xs" /><Text size="xs" c="dimmed">Спрашиваю модель…</Text></Group>}
          <Anchor component={Link} to="/settings/llm" size="xs" ml="auto" mb={6}>Настройки LLM</Anchor>
        </Group>

        {fill.error && (
          <Alert color="red" title="Не удалось получить предложения">
            <Stack gap="xs">
              <Text size="sm">{fill.error.message}</Text>
              <Group><Button size="xs" variant="light" onClick={() => request(false)}>Повторить</Button></Group>
            </Stack>
          </Alert>
        )}

        {!loading && result && result.warnings.length > 0 && (
          <Alert color="yellow">
            <Stack gap={2}>{result.warnings.map((warning, i) => <Text key={i} size="xs">{warning}</Text>)}</Stack>
          </Alert>
        )}

        {!loading && result && offered === 0 && <Text size="sm" c="dimmed">Новых значений нет</Text>}

        {result && offered > 0 && (
          <Table.ScrollContainer minWidth={620}>
            <Table verticalSpacing={6}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th w={32} />
                  <Table.Th>Поле</Table.Th>
                  <Table.Th>Было</Table.Th>
                  <Table.Th>Стало</Table.Th>
                  <Table.Th>Причина</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {result.fields.map((item) => (
                  <Row key={item.field} item={item} label={label(item.field)} checked={checked.has(item.field)}
                    disabled={loading} onToggle={(on) => toggle(item.field, on)} />
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}

        {result && result.fields.length > 0 && (
          <Text size="xs" c="dimmed">Поля с ручными правками не предлагаются.</Text>
        )}

        {apply.error && <Alert color="red"><Text size="sm">{apply.error.message}</Text></Alert>}

        {result && (
          <Group justify="space-between" align="flex-end">
            <Text size="xs" c="dimmed">
              токены: {result.input_tokens} / {result.output_tokens} · {(result.duration_ms / 1000).toFixed(1)} с · {result.model}
            </Text>
            <Group gap="xs">
              <Button size="xs" variant="subtle" disabled={apply.isPending} onClick={onClose}>
                {offered === 0 ? 'Закрыть' : 'Отмена'}
              </Button>
              {offered > 0 && (
                <Button size="xs" loading={apply.isPending} disabled={loading || checked.size === 0} onClick={applyChosen}>
                  Применить выбранное ({checked.size})
                </Button>
              )}
            </Group>
          </Group>
        )}
      </Stack>
    </Modal>
  )
}

/** The «Дозаполнить» button of the metadata block: unavailable without a preset or a key. */
export function MetadataFillButton({ vacancyId }: { vacancyId: number }) {
  const llm = useLlmConfig()
  const [opened, setOpened] = useState(false)
  const [preset, setPreset] = useState<string | null>(null)
  const presets = llm.data?.metadata_presets ?? []
  const chosen = presets.find((p) => p.id === (preset ?? llm.data?.default_metadata_preset ?? presets[0]?.id)) ?? null
  const reason = llm.data === undefined
    ? 'Настройки LLM не загрузились'
    : presets.length === 0
      ? 'Нет пресета дозаполнения'
      : !chosen
        ? 'Выберите пресет дозаполнения'
        : !llm.data.keys[chosen.provider]?.set
          ? `Не задан ключ API провайдера ${chosen.provider}`
          : null
  return (
    <>
      <Group gap="xs" wrap="nowrap">
        <Tooltip multiline maw={280} disabled={!reason} label={reason && <Text size="xs">{reason}</Text>}>
          <span>
            <Button size="xs" variant="light" disabled={!!reason} onClick={() => setOpened(true)}>Дозаполнить</Button>
          </span>
        </Tooltip>
        {reason && llm.data !== undefined && <Anchor component={Link} to="/settings/llm" size="xs">Настройки → LLM</Anchor>}
      </Group>
      <MetadataFillModal opened={opened} onClose={() => setOpened(false)} vacancyId={vacancyId}
        presetId={preset} onPreset={setPreset} />
    </>
  )
}
