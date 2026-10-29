import {
  ActionIcon,
  Autocomplete,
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

import { useFacets, useSkills } from '../api/hooks'
import type { FieldOut, FieldType, Skill, VacancyDetail } from '../api/types'
import { formatSkill, formatValue, valueLabel } from '../lib/format'
import { skillKey, useKnownSkillNames } from '../lib/skills'
import { formatPositionValue, positionDiffers } from './Positions'
import { AddToRegistry } from './SkillDialogs'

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

const isSkills = (value: Value): value is Skill[] =>
  Array.isArray(value) && value.every((v) => typeof v === 'object' && v !== null && 'name' in v)

/** Skills found in the text and added to the platform's (spec 007 §3.1). */
const extractedSkills = (value: Value): Skill[] => (isSkills(value) ? value.filter((s) => s.extracted) : [])

/** Without the `extracted` marks: what an override of the value stores. */
function unmarked(value: Value): Value {
  return isSkills(value) ? value.map((s) => Object.fromEntries(Object.entries(s).filter(([k]) => k !== 'extracted'))) : value
}

const same = (a: Value, b: Value) => JSON.stringify(unmarked(a)) === JSON.stringify(unmarked(b))

/** The platform's skills as usual, the ones from the text dimmed. */
function SkillsValue({ skills }: { skills: Skill[] }) {
  return (
    <Text size="sm">
      {skills.map((skill, i) => (
        <span key={i}>
          {i > 0 && ', '}
          {skill.extracted ? <Text span size="sm" c="dimmed" title="Найдено в тексте">{formatSkill(skill)}</Text> : formatSkill(skill)}
        </span>
      ))}
    </Text>
  )
}

/** Skills: name, minimum years, "nice to have" (spec §5.2). */
function SkillsEditor({ value, onChange, suggestions }: { value: Skill[]; onChange: (v: Skill[]) => void; suggestions: string[] }) {
  const known = useKnownSkillNames()
  const update = (i: number, patch: Partial<Skill>) => onChange(value.map((s, j) => (j === i ? { ...s, ...patch } : s)))
  return (
    <Stack gap={4}>
      {value.map((skill, i) => (
        <Group key={i} gap={4} wrap="nowrap">
          <Autocomplete size="xs" flex={1} data={suggestions} value={skill.name} limit={20}
            onChange={(name) => update(i, { name })} placeholder="навык" />
          <NumberInput size="xs" w={70} min={0} placeholder="лет" value={skill.min_years ?? ''}
            onChange={(v) => update(i, { min_years: v === '' ? undefined : Number(v) })} />
          <Tooltip label="Необязательный (будет плюсом)">
            <Checkbox size="xs" checked={!!skill.optional} onChange={(e) => update(i, { optional: e.currentTarget.checked || undefined })} />
          </Tooltip>
          {known && skill.name.trim() && !known.has(skillKey(skill.name)) && <AddToRegistry name={skill.name.trim()} />}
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
  const registry = useSkills().data?.skills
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

  // Free-form lists autocomplete from the field's catalog and values already seen in the database;
  // skills — canonical names of the registry first (spec 007 §3.2).
  function suggestions(f: FieldOut): string[] {
    if (f.type !== 'string_list' && f.type !== 'skill_list') return f.values
    const seen = (facets.data?.values[f.name] ?? []).map(([v]) => v)
    const canonical = f.type === 'skill_list' ? (registry ?? []).filter((s) => !s.not_skill).map((s) => s.name) : []
    return [...new Set([...canonical, ...f.values, ...seen])]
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
            // Skills from the text added to the platform's make the value partly extracted (007 §3.1).
            const fromText = extractedSkills(platform)
            const extracted = origin === 'extracted' || fromText.length > 0
            // A confirmed extracted value is an override equal to it (spec §5.3 p.7).
            const confirmed = overridden && extracted && same(platform, effective)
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
                        {!overridden && isSkills(effective) && fromText.length > 0
                          ? <SkillsValue skills={effective} />
                          : <Text size="sm" c={empty ? 'dimmed' : undefined}>{formatValue(name, effective)}</Text>}
                        {confirmed && (
                          <Tooltip label="Извлечено из текста и подтверждено"><Badge size="xs" color="teal" variant="light">подтверждено</Badge></Tooltip>
                        )}
                        {overridden && !confirmed && <Badge size="xs" color="orange" variant="light">изменено вручную</Badge>}
                        {!overridden && extracted && (
                          <Tooltip label={origin === 'extracted' ? 'Извлечено из текста автоматически' : 'Серым — навыки, найденные в тексте, в дополнение к навыкам площадки'}>
                            <Badge size="xs" color="gray" variant="light">{origin === 'extracted' ? 'из текста' : `+${fromText.length} из текста`}</Badge>
                          </Tooltip>
                        )}
                      </Group>
                      {overridden && !same(platform, effective) && (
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
                        <Tooltip label="Подтвердить значение из текста"><ActionIcon size="sm" variant="subtle" color="teal" loading={saving} onClick={() => onSet(name, unmarked(effective))}><IconCheck size={14} /></ActionIcon></Tooltip>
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
