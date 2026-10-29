import {
  ActionIcon,
  Badge,
  Button,
  Checkbox,
  Group,
  MultiSelect,
  NumberInput,
  Select,
  Stack,
  Table,
  TagsInput,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { IconArrowBackUp, IconCheck, IconEraser, IconPencil, IconPlus, IconTrash, IconX } from '@tabler/icons-react'
import { useState } from 'react'

import { useFacets } from '../api/hooks'
import type { FieldOut, FieldType, Skill, VacancyDetail } from '../api/types'
import { formatValue, valueLabel } from '../lib/format'
import { formatPositionValue, positionDiffers } from './Positions'

type Value = unknown

interface Props {
  vacancy: VacancyDetail
  fields: FieldOut[]
  saving: boolean
  onSet: (name: string, value: Value) => Promise<unknown>
  onReset: (name: string) => Promise<unknown>
}

function guessType(value: Value): FieldType {
  if (Array.isArray(value)) return 'string_list'
  if (typeof value === 'number') return 'number'
  if (typeof value === 'boolean') return 'bool'
  return 'string'
}

/** Skills: name, minimum years, "nice to have" (spec §5.2). */
function SkillsEditor({ value, onChange, suggestions }: { value: Skill[]; onChange: (v: Skill[]) => void; suggestions: string[] }) {
  const update = (i: number, patch: Partial<Skill>) => onChange(value.map((s, j) => (j === i ? { ...s, ...patch } : s)))
  return (
    <Stack gap={4}>
      {value.map((skill, i) => (
        <Group key={i} gap={4} wrap="nowrap">
          <TagsInput size="xs" flex={1} maxTags={1} data={suggestions} value={skill.name ? [skill.name] : []}
            onChange={(v) => update(i, { name: v[0] ?? '' })} placeholder="навык" />
          <NumberInput size="xs" w={70} min={0} placeholder="лет" value={skill.min_years ?? ''}
            onChange={(v) => update(i, { min_years: v === '' ? undefined : Number(v) })} />
          <Tooltip label="Необязательный (будет плюсом)">
            <Checkbox size="xs" checked={!!skill.optional} onChange={(e) => update(i, { optional: e.currentTarget.checked || undefined })} />
          </Tooltip>
          <ActionIcon size="sm" variant="subtle" color="gray" onClick={() => onChange(value.filter((_, j) => j !== i))}><IconTrash size={14} /></ActionIcon>
        </Group>
      ))}
      <Button size="compact-xs" variant="subtle" leftSection={<IconPlus size={12} />} onClick={() => onChange([...value, { name: '' }])}>
        навык
      </Button>
    </Stack>
  )
}

/** Drop empty names and unset keys so the API validation passes. */
function cleanSkills(skills: Skill[]): Skill[] {
  return skills
    .filter((s) => s.name.trim())
    .map((s) => ({
      name: s.name.trim(),
      ...(s.min_years != null ? { min_years: s.min_years } : {}),
      ...(s.optional ? { optional: true } : {}),
    }))
}

export function Editor({ type, values, field, initial, onSave, onCancel }: {
  type: FieldType
  values: string[]
  field: string
  initial: Value
  onSave: (v: Value) => void
  onCancel: () => void
}) {
  const [value, setValue] = useState<Value>(initial ?? (type.endsWith('list') ? [] : ''))
  const options = values.map((v) => ({ value: v, label: valueLabel(field, v) }))
  const input = (() => {
    switch (type) {
      case 'number':
        return <NumberInput size="xs" thousandSeparator=" " value={value as number} onChange={(v) => setValue(v === '' ? null : Number(v))} autoFocus />
      case 'bool':
        return <Select size="xs" data={[{ value: 'true', label: 'да' }, { value: 'false', label: 'нет' }]}
          value={value === true ? 'true' : value === false ? 'false' : null} onChange={(v) => setValue(v === 'true')} />
      case 'enum':
        return <Select size="xs" data={options} value={(value as string) || null} onChange={setValue} autoFocus />
      case 'enum_list':
        return <MultiSelect size="xs" data={options} value={(value as string[]) ?? []} onChange={setValue} />
      case 'string_list':
        return <TagsInput size="xs" data={values} value={(value as string[]) ?? []} onChange={setValue} placeholder="Enter — добавить" autoFocus />
      case 'skill_list':
        return <SkillsEditor value={(value as Skill[]) ?? []} onChange={setValue} suggestions={values} />
      default:
        return <TextInput size="xs" value={String(value ?? '')} onChange={(e) => setValue(e.currentTarget.value)} autoFocus
          onKeyDown={(e) => e.key === 'Enter' && onSave(value)} />
    }
  })()
  return (
    <Group gap={4} wrap="nowrap">
      <div style={{ flex: 1 }}>{input}</div>
      <ActionIcon color="green" variant="light" onClick={() => onSave(type === 'skill_list' ? cleanSkills((value as Skill[]) ?? []) : value)}><IconCheck size={14} /></ActionIcon>
      <ActionIcon color="gray" variant="subtle" onClick={onCancel}><IconX size={14} /></ActionIcon>
    </Group>
  )
}

export function MetadataTable({ vacancy, fields, saving, onSet, onReset }: Props) {
  const facets = useFacets()
  const [editing, setEditing] = useState<string | null>(null)
  const [newName, setNewName] = useState('')
  const [newValue, setNewValue] = useState('')
  const known = new Set(fields.map((f) => f.name))
  const extraNames = [
    ...new Set([...Object.keys(vacancy.source_metadata), ...Object.keys(vacancy.manual_metadata)]),
  ]
    .filter((k) => !known.has(k) && k !== 'title' && k !== 'description_text')
    .sort()
  const rows: { name: string; label: string; type: FieldType; values: string[] }[] = [
    ...fields.map((f) => ({ name: f.name, label: f.label, type: f.type, values: suggestions(f) })),
    ...extraNames.map((n) => ({
      name: n,
      label: n,
      type: guessType(vacancy.manual_metadata[n] ?? vacancy.source_metadata[n]),
      values: [],
    })),
  ]

  // Free-form lists autocomplete from the field's catalog and values already seen in the database.
  function suggestions(f: FieldOut): string[] {
    if (f.type !== 'string_list' && f.type !== 'skill_list') return f.values
    const seen = (facets.data?.values[f.name] ?? []).map(([v]) => v)
    return [...new Set([...f.values, ...seen])]
  }

  const save = async (name: string, value: Value) => {
    await onSet(name, value)
    setEditing(null)
  }

  return (
    <Stack gap="xs">
      <Table verticalSpacing={6} highlightOnHover layout="fixed">
        <Table.Tbody>
          {rows.map(({ name, label, type, values }) => {
            const overridden = name in vacancy.manual_metadata
            const effective = vacancy.metadata[name]
            const platform = vacancy.source_metadata[name]
            const origin = vacancy.metadata_origin[name]
            const empty = effective === undefined
            const extracted = origin === 'extracted'
            // A confirmed extracted value is an override equal to it (spec §5.3 p.7).
            const confirmed = overridden && extracted && JSON.stringify(platform) === JSON.stringify(effective)
            if (empty && !overridden && editing !== name && !known.has(name)) return null
            return (
              <Table.Tr key={name}>
                <Table.Td w={130} valign="top">
                  <Text size="sm" c="dimmed">{label}</Text>
                </Table.Td>
                <Table.Td style={{ overflowWrap: 'anywhere' }}>
                  {editing === name ? (
                    <Editor type={type} values={values} field={name} initial={effective}
                      onSave={(v) => save(name, v)} onCancel={() => setEditing(null)} />
                  ) : (
                    <Stack gap={2}>
                      <Group gap={6}>
                        <Text size="sm" c={empty ? 'dimmed' : undefined}>{formatValue(name, effective)}</Text>
                        {confirmed && (
                          <Tooltip label="Извлечено из текста и подтверждено"><Badge size="xs" color="teal" variant="light">подтверждено</Badge></Tooltip>
                        )}
                        {overridden && !confirmed && <Badge size="xs" color="orange" variant="light">изменено вручную</Badge>}
                        {!overridden && extracted && (
                          <Tooltip label="Извлечено из текста автоматически"><Badge size="xs" color="gray" variant="light">из текста</Badge></Tooltip>
                        )}
                      </Group>
                      {overridden && JSON.stringify(platform) !== JSON.stringify(effective) && (
                        <Text size="xs" c="dimmed">с площадки: {formatValue(name, platform)}</Text>
                      )}
                      {positionDiffers(vacancy, name) && (
                        <Text size="xs" c="violet.6">у позиции: {formatPositionValue(vacancy.position_metadata, name)}</Text>
                      )}
                    </Stack>
                  )}
                </Table.Td>
                <Table.Td w={84} valign="top" px={0}>
                  {editing !== name && (
                    <Group gap={2} justify="end" wrap="nowrap">
                      {!overridden && extracted && !empty && (
                        <Tooltip label="Подтвердить значение из текста"><ActionIcon size="sm" variant="subtle" color="teal" loading={saving} onClick={() => onSet(name, effective)}><IconCheck size={14} /></ActionIcon></Tooltip>
                      )}
                      <Tooltip label="Изменить"><ActionIcon size="sm" variant="subtle" onClick={() => setEditing(name)}><IconPencil size={14} /></ActionIcon></Tooltip>
                      {!empty && (
                        <Tooltip label="Очистить"><ActionIcon size="sm" variant="subtle" color="gray" loading={saving} onClick={() => onSet(name, null)}><IconEraser size={14} /></ActionIcon></Tooltip>
                      )}
                      {overridden && (
                        <Tooltip label={confirmed ? 'Снять подтверждение' : 'Вернуть значение с площадки'}><ActionIcon size="sm" variant="subtle" color="orange" loading={saving} onClick={() => onReset(name)}><IconArrowBackUp size={14} /></ActionIcon></Tooltip>
                      )}
                    </Group>
                  )}
                </Table.Td>
              </Table.Tr>
            )
          })}
        </Table.Tbody>
      </Table>
      <Group gap="xs" align="end">
        <TextInput size="xs" label="Новое поле" placeholder="my.note" value={newName} onChange={(e) => setNewName(e.currentTarget.value.trim())} />
        <TextInput size="xs" label="Значение" flex={1} value={newValue} onChange={(e) => setNewValue(e.currentTarget.value)} />
        <Button size="xs" variant="light" leftSection={<IconPlus size={14} />} disabled={!newName || !newValue} loading={saving}
          onClick={async () => {
            await onSet(newName, newValue)
            setNewName('')
            setNewValue('')
          }}>
          Добавить
        </Button>
      </Group>
    </Stack>
  )
}
