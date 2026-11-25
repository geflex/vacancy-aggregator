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
import { modals } from '@mantine/modals'
import { IconArrowBackUp, IconCheck, IconEraser, IconPencil, IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import type { ReactNode } from 'react'

import { useFacets, useSkills } from '../api/hooks'
import type { FieldOut, FieldType, Mention, Skill, VacancyDetail } from '../api/types'
import { formatSalary, formatValue, valueLabel } from '../lib/format'
import { formatPlaces, type PlaceIndex, placeGroups, usePlaceIndex } from '../lib/places'
import { pickValue, valueSpans } from '../lib/pick'
import { skillKey, useKnownSkillNames } from '../lib/skills'
import type { Span } from '../lib/textmap'
import { EDITOR_ROOT, EditorButtons, selectEnter, useEditorKeys, usePickMode, useSelectEnter, useSelectOnMount } from './EditorParts'
import { extractText, usePicker } from './Picker'
import { SALARY_KEYS, formatPositionValue, positionDiffers } from './Positions'
import { SalaryEditor, salarySpans } from './SalaryEditor'
import { AddToRegistry } from './SkillDialogs'
import { PlaceSelect } from './PlaceSelect'
import { cleanSkills, GROUP_LABELS, inGroup, SkillGroupEditor, SkillsValue } from './SkillGroups'
import { useCompanyFilter, useSkillFilter, useSpecializationFilter } from '../lib/synonyms'

type Value = unknown

interface Props {
  vacancy: VacancyDetail
  fields: FieldOut[]
  saving: boolean
  onSet: (name: string, value: Value) => Promise<unknown>
  /** Several fields in one edit (one undo step): the salary, confirming, clearing. */
  onPatch: (set: Record<string, Value>, reset: string[]) => Promise<unknown>
  /** «Вернуть исходное» of a hand-filled field (spec 047 §3.4). */
  onResetFill?: (field: string) => Promise<unknown>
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

/** Skills: name, minimum years, "nice to have" (spec §5.2) — on the comparison screen. */
function SkillsEditor({ value, onChange, suggestions }: { value: Skill[]; onChange: (v: Skill[]) => void; suggestions: string[] }) {
  const skillFilter = useSkillFilter()
  const known = useKnownSkillNames()
  const update = (i: number, patch: Partial<Skill>) => onChange(value.map((s, j) => (j === i ? { ...s, ...patch } : s)))
  return (
    <Stack gap={4}>
      {value.map((skill, i) => (
        <Group key={i} gap={4} wrap="nowrap">
          <Autocomplete size="xs" flex={1} data={suggestions} filter={skillFilter} value={skill.name} limit={20}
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

/** «Локация» (spec 022 §4.2): the tree of the places registry, a country or a city. */
function PlaceEditor({ index, initial, onSave, onCancel }: {
  index: PlaceIndex
  initial: Value
  onSave: (v: Value) => void
  onCancel: () => void
}) {
  const [value, setValue] = useState<string[]>(Array.isArray(initial) ? initial.map(String) : [])
  const save = () => onSave(value)
  useEditorKeys(save, onCancel)
  const multiEnter = useSelectEnter(save)
  return (
    <Group gap={4} wrap="nowrap" {...EDITOR_ROOT}>
      <div style={{ flex: 1 }} onKeyDownCapture={multiEnter}>
        <PlaceSelect size="xs" index={index} value={value} onChange={setValue} autoFocus defaultDropdownOpened
          placeholder="Страна или город" />
      </div>
      <EditorButtons onSave={save} onCancel={onCancel} />
    </Group>
  )
}

/** The place as chips by country; the platform's own location under them when it reads otherwise. */
function PlaceValue({ place, location, index }: { place: Value; location: Value; index: PlaceIndex }) {
  const groups = placeGroups(place, index)
  const raw = formatPlaces(undefined, location, index)
  return (
    <Stack gap={2}>
      {groups.length ? (
        <Group gap={4}>{groups.map((g) => <Badge key={g} size="sm" variant="light" color="gray" tt="none" fw={500}>{g}</Badge>)}</Group>
      ) : (
        <Text size="sm" c="dimmed">—</Text>
      )}
      {raw && raw !== groups.join('; ') && <Text size="xs" c="dimmed">на площадке: {raw}</Text>}
    </Stack>
  )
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
  const [hint, setHint] = useState<string | null>(null)
  const picker = usePicker()
  // Specializations and companies are found by synonyms too (spec 008 §2.2).
  const specializationFilter = useSpecializationFilter()
  const companyFilter = useCompanyFilter('name', field === 'company')
  const options = values.map((v) => ({ value: v, label: valueLabel(field, v) }))
  const save = () => onSave(type === 'skill_list' ? cleanSkills((value as Skill[]) ?? []) : value)
  const saveSoon = useEditorKeys(save, onCancel)
  const selected = useSelectOnMount()
  const multiEnter = useSelectEnter(save)

  // Picking from the description (spec 008 §3): the extractor on the fragment, then the type's parsing.
  usePickMode(field, async (pick) => {
    const { metadata } = await extractText(pick.text)
    const picked = pickValue(type, field, pick.text, metadata, value, values)
    setHint('error' in picked ? picked.error : null)
    if ('value' in picked) setValue(picked.value)
  }, picker?.map ? valueSpans(field, value, picker.map.text, picker.mentions) : [])

  const input = (() => {
    switch (type) {
      case 'number':
        return <NumberInput ref={selected} size="xs" thousandSeparator=" " value={value as number} onChange={(v) => setValue(v === '' ? null : Number(v))} />
      case 'bool':
        return <Select size="xs" data={[{ value: 'true', label: 'да' }, { value: 'false', label: 'нет' }]}
          value={value === true ? 'true' : value === false ? 'false' : null} onChange={(v) => setValue(v === 'true')} onOptionSubmit={saveSoon} onKeyDownCapture={selectEnter(save)} autoFocus defaultDropdownOpened allowDeselect={false} />
      case 'enum':
        return <Select size="xs" data={options} value={(value as string) || null} onChange={setValue} onOptionSubmit={saveSoon} onKeyDownCapture={selectEnter(save)} autoFocus defaultDropdownOpened allowDeselect={false} />
      case 'enum_list':
        return <MultiSelect size="xs" data={options} value={(value as string[]) ?? []} onChange={setValue} autoFocus defaultDropdownOpened />
      case 'string_list':
        return <TagsInput size="xs" data={values} filter={field === 'specialization' ? specializationFilter : undefined} value={(value as string[]) ?? []} onChange={setValue} placeholder="Enter — добавить" autoFocus />
      case 'skill_list':
        return <SkillsEditor value={(value as Skill[]) ?? []} onChange={setValue} suggestions={values} />
      default:
        // The company: canonical names of the registry (spec 021 §4.1).
        if (field === 'company' && values.length)
          return <Autocomplete ref={selected} size="xs" data={values} filter={companyFilter} limit={20} value={String(value ?? '')} onChange={setValue} />
        return <TextInput ref={selected} size="xs" value={String(value ?? '')} onChange={(e) => setValue(e.currentTarget.value)} />
    }
  })()
  return (
    <Stack gap={2} {...EDITOR_ROOT}>
      <Group gap={4} wrap="nowrap">
        <div style={{ flex: 1 }} onKeyDownCapture={type === 'enum_list' ? multiEnter : undefined}>{input}</div>
        <EditorButtons onSave={save} onCancel={onCancel} />
      </Group>
      {hint && <Text size="xs" c="orange.7">{hint}</Text>}
    </Stack>
  )
}

export function MetadataTable({ vacancy, fields, saving, onSet, onPatch, onResetFill }: Props) {
  const facets = useFacets()
  const registry = useSkills().data?.skills
  const places = usePlaceIndex()
  const picker = usePicker()
  const [editing, setEditing] = useState<string | null>(null)
  // The open skill group editor's list (both groups): the other group's row shows it at once (008 §5.2, B67).
  const [skillDraft, setSkillDraft] = useState<{ key: string; skills: Skill[] } | null>(null)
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
    if (f.name === 'company') return (facets.data?.values.company ?? []).map(([v]) => v)
    if (f.type !== 'string_list' && f.type !== 'skill_list' && f.name !== 'salary_currency') return f.values
    const seen = (facets.data?.values[f.name] ?? []).map(([v]) => v)
    const canonical = f.type === 'skill_list' ? (registry ?? []).filter((s) => !s.not_skill).map((s) => s.name) : []
    return [...new Set([...canonical, ...f.values, ...seen])]
  }

  const save = async (name: string, value: Value) => {
    await onSet(name, value)
    setEditing(null)
  }

  /** Hovering a value taken from the text or set by hand highlights it there (spec 008 §4). */
  const hover = (spans: (text: string, mentions: Mention[]) => Span[]) => ({
    onMouseEnter: () => picker?.map && picker.setHover(spans(picker.map.text, picker.mentions)),
    onMouseLeave: () => picker?.setHover([]),
  })
  // Taken from the text or set by hand; skills — all of them, the registry finds them in the text.
  const highlightable = (name: string) =>
    name in vacancy.manual_metadata || vacancy.metadata_origin[name] === 'extracted' || name === 'skills'

  /** The label stays, the editor starts where the value does and spans to the right edge (spec 008 §2). */
  const editorRow = (key: string, label: ReactNode, editor: ReactNode) => (
    <Table.Tr key={key}>
      <Table.Td valign="top">{label}</Table.Td>
      <Table.Td colSpan={2}>
        <Stack gap={2}>
          {editor}
          {picker?.map && <Text size="xs" c="blue.7">Кликните слово или выделите фрагмент в описании</Text>}
        </Stack>
      </Table.Td>
    </Table.Tr>
  )
  const fieldLabel = (label: string) => <Text size="sm" c="dimmed">{label}</Text>

  /**
   * A row of one field or of several shown as one (the salary, spec 008 §2.1): marks and actions
   * over all of them.
   */
  const fieldRow = ({ key, label, names, display, platformDisplay, spans, onEdit, derived }: {
    key: string
    /** Derived from the platform's location by the places registry (spec 022), not from the text. */
    derived?: boolean
    label: string
    names: string[]
    display: ReactNode
    platformDisplay: string
    spans: (text: string, mentions: Mention[]) => Span[]
    onEdit?: () => void
  }) => {
    const { manual_metadata: manual, source_metadata: source, metadata, metadata_origin: origin } = vacancy
    const overriddenNames = names.filter((n) => n in manual)
    const overridden = overriddenNames.length > 0
    // The hand fill's value: not hidden by a manual edit and confirmed (spec 047 §6.2).
    const filled = overridden ? [] : names.filter((n) => origin[n] === 'llm')
    const previous = names
      .map((n) => ({ name: n, entry: vacancy.filled_previous?.[n] }))
      .find(({ name, entry }) => entry && !same(entry.value, metadata[name]))
    const resetFilled = () =>
      modals.openConfirmModal({
        title: 'Вернуть исходное значение?',
        children: (
          <Text size="sm">
            Дозаполненное значение будет заменено прежним значением поля, либо поле станет пустым.
          </Text>
        ),
        labels: { confirm: 'Вернуть', cancel: 'Отмена' },
        onConfirm: () => {
          if (!onResetFill) return
          void Promise.all(filled.map((n) => onResetFill(n)))
        },
      })
    // Skills from the text added to the platform's make the value partly extracted (007 §3.1).
    const fromText = names.flatMap((n) => extractedSkills(source[n]))
    const extractedNames = names.filter((n) => origin[n] === 'extracted' || extractedSkills(source[n]).length > 0)
    const extracted = extractedNames.length > 0
    // A confirmed extracted value is an override equal to it (spec §5.3 p.7).
    const platformDiffers = overriddenNames.some((n) => !same(source[n], metadata[n]))
    const confirmed = overridden && extracted && !platformDiffers
    const empty = names.every((n) => metadata[n] === undefined)
    const wholeExtracted = extractedNames.some((n) => origin[n] === 'extracted')
    return (
      <Table.Tr key={key} {...hover(spans)}>
        <Table.Td valign="top">{fieldLabel(label)}</Table.Td>
        <Table.Td style={{ overflowWrap: 'anywhere' }}>
          <Stack gap={2} className={onEdit ? 'metadata-value' : undefined} onClick={onEdit}>
            <Group gap={6}>
              {display}
              {confirmed && (
                <Tooltip label="Извлечено из текста и подтверждено"><Badge size="xs" color="teal" variant="light">подтверждено</Badge></Tooltip>
              )}
              {filled.length > 0 && (
                <Tooltip label="Заполнено моделью и подтверждено">
                  <Badge size="xs" color="violet" variant="light">дозаполнено</Badge>
                </Tooltip>
              )}
              {overridden && !confirmed && <Badge size="xs" color="orange" variant="light">изменено вручную</Badge>}
              {!overridden && extracted && (
                <Tooltip label={derived ? 'Выведено из локации по реестру мест' : wholeExtracted ? 'Извлечено из текста автоматически' : 'Серым — навыки, найденные в тексте, в дополнение к навыкам площадки'}>
                  <Badge size="xs" color="gray" variant="light">{derived ? 'по локации' : wholeExtracted ? 'из текста' : `+${fromText.length} из текста`}</Badge>
                </Tooltip>
              )}
            </Group>
            {platformDiffers && <Text size="xs" c="dimmed">с площадки: {platformDisplay}</Text>}
            {previous && <Text size="xs" c="dimmed">на площадке: {formatValue(previous.name, previous.entry?.value)}</Text>}
            {positionDiffers(vacancy, names[0]) && (
              <Text size="xs" c="violet.6">у позиции: {formatPositionValue(vacancy.position_metadata, names[0])}</Text>
            )}
          </Stack>
        </Table.Td>
        <Table.Td valign="top" px={0}>
          <Group gap={2} justify="end" wrap="nowrap">
            {!overridden && extracted && !empty && (
              <Tooltip label="Подтвердить значение из текста">
                <ActionIcon size="sm" variant="subtle" color="teal" loading={saving}
                  onClick={() => onPatch(Object.fromEntries(extractedNames.map((n) => [n, unmarked(metadata[n])])), [])}>
                  <IconCheck size={14} />
                </ActionIcon>
              </Tooltip>
            )}
            {onEdit && (
              <Tooltip label="Изменить"><ActionIcon size="sm" variant="subtle" onClick={onEdit}><IconPencil size={14} /></ActionIcon></Tooltip>
            )}
            {!empty && (
              <Tooltip label="Очистить">
                <ActionIcon size="sm" variant="subtle" color="gray" loading={saving}
                  onClick={() => onPatch(Object.fromEntries(names.filter((n) => metadata[n] !== undefined).map((n) => [n, null])), [])}>
                  <IconEraser size={14} />
                </ActionIcon>
              </Tooltip>
            )}
            {overridden && (
              <Tooltip label={confirmed ? 'Снять подтверждение' : 'Вернуть значение с площадки'}>
                <ActionIcon size="sm" variant="subtle" color="orange" loading={saving} onClick={() => onPatch({}, overriddenNames)}><IconArrowBackUp size={14} /></ActionIcon>
              </Tooltip>
            )}
            {filled.length > 0 && (
              <Tooltip label="Вернуть исходное значение">
                <ActionIcon size="sm" variant="subtle" color="violet" loading={saving} onClick={resetFilled}><IconArrowBackUp size={14} /></ActionIcon>
              </Tooltip>
            )}
          </Group>
        </Table.Td>
      </Table.Tr>
    )
  }

  return (
    <Stack gap="xs">
      <Table.ScrollContainer minWidth={360}>
        <Table verticalSpacing={6} highlightOnHover layout="fixed">
          {/* Widths of the columns: an editor row spans the value and the actions (spec 008 §2). */}
          <colgroup>
            <col style={{ width: 130 }} />
            <col />
            <col style={{ width: 84 }} />
          </colgroup>
          <Table.Tbody>
            {rows.flatMap(({ name, label, type, values }) => {
              const effective = vacancy.metadata[name]
              // The salary fields are one row «Зарплата» (spec 008 §2.1).
              if (SALARY_KEYS.includes(name)) {
                if (name !== SALARY_KEYS[0]) return []
                const currencies = rows.find((r) => r.name === 'salary_currency')?.values ?? []
                if (editing === 'salary') {
                  return [editorRow('salary', fieldLabel('Зарплата'), <SalaryEditor initial={vacancy.metadata} currencies={currencies}
                    platform={vacancy.source_metadata} overridden={SALARY_KEYS.filter((k) => k in vacancy.manual_metadata)}
                    onSave={(set, reset) => (Object.keys(set).length || reset.length ? onPatch(set, reset) : Promise.resolve()).then(() => setEditing(null))}
                    onCancel={() => setEditing(null)} />)]
                }
                const shown = Object.fromEntries(SALARY_KEYS.filter(highlightable).map((k) => [k, vacancy.metadata[k]]))
                const salary = formatSalary(vacancy.metadata)
                return [fieldRow({
                  key: 'salary', label: 'Зарплата', names: SALARY_KEYS,
                  display: <Text size="sm" c={salary ? undefined : 'dimmed'}>{salary ?? '—'}</Text>,
                  platformDisplay: formatSalary(vacancy.source_metadata) ?? '—',
                  spans: (text, mentions) => salarySpans(shown, text, mentions),
                  onEdit: () => setEditing('salary'),
                })]
              }
              // The platform's location is shown under «Локация» and not edited (spec 022 §4.2).
              if (name === 'location') return []
              if (name === 'place') {
                if (editing === name) {
                  return [editorRow(name, fieldLabel(label), <PlaceEditor index={places} initial={effective}
                    onSave={(v) => save(name, v)} onCancel={() => setEditing(null)} />)]
                }
                return [fieldRow({
                  key: name, label, names: [name],
                  display: <PlaceValue place={effective} location={vacancy.metadata.location} index={places} />,
                  platformDisplay: formatPlaces(vacancy.source_metadata.place, vacancy.source_metadata.location, places) || '—',
                  spans: (text, mentions) => (highlightable(name) ? valueSpans(name, effective, text, mentions) : []),
                  onEdit: () => setEditing(name),
                  derived: true,
                })]
              }
              const overridden = name in vacancy.manual_metadata
              const empty = effective === undefined
              if (empty && !overridden && editing !== name && !known.has(name)) return []
              const skills = type === 'skill_list'
              if (!skills && editing === name) {
                return [editorRow(name, fieldLabel(label), <Editor type={type} values={values} field={name} initial={effective}
                  onSave={(v) => save(name, v)} onCancel={() => setEditing(null)} />)]
              }
              const spansOf = (value: Value) => (text: string, mentions: Mention[]) => (highlightable(name) ? valueSpans(name, value, text, mentions) : [])
              const field = fieldRow({
                key: name, label, names: [name],
                display: skills
                  ? empty && <Text size="sm" c="dimmed">—</Text>
                  : <Text size="sm" c={empty ? 'dimmed' : undefined}>{formatValue(name, effective)}</Text>,
                platformDisplay: formatValue(name, vacancy.source_metadata[name]),
                spans: spansOf(effective),
                onEdit: skills ? undefined : () => setEditing(name),
              })
              if (!skills) return [field]
              // Skills: a row per group, each edited separately (spec 008 §5).
              const all = isSkills(effective) ? effective : []
              const groups = (['required', 'optional'] as const).map((group) => {
                const key = `${name}:${group}`
                const groupLabel = <Text size="xs" c="dimmed" pl="xs">{GROUP_LABELS[group]}</Text>
                if (editing === key) {
                  return editorRow(key, groupLabel, <SkillGroupEditor initial={all} group={group} suggestions={values}
                    onDraft={(skills) => setSkillDraft({ key, skills })}
                    onSave={(v) => save(name, v)} onCancel={() => setEditing(null)} />)
                }
                const saved = all.filter((s) => inGroup(s, group))
                // The other group is being edited: its moves show here before saving.
                const draft = skillDraft && skillDraft.key === editing && editing.startsWith(`${name}:`) ? skillDraft.skills : null
                const members = draft ? draft.filter((s) => s.name.trim() && inGroup(s, group)) : saved
                const movedIn = new Set(members.filter((s) => !saved.some((x) => skillKey(x.name) === skillKey(s.name))).map((s) => skillKey(s.name)))
                return (
                  <Table.Tr key={key} {...hover(spansOf(members))}>
                    <Table.Td valign="top">{groupLabel}</Table.Td>
                    <Table.Td style={{ overflowWrap: 'anywhere' }}>
                      <div className="metadata-value" onClick={() => setEditing(key)}><SkillsValue skills={members} moved={movedIn} /></div>
                    </Table.Td>
                    <Table.Td valign="top" px={0}>
                      <Group gap={2} justify="end" wrap="nowrap">
                        <Tooltip label={`Изменить «${GROUP_LABELS[group]}»`}><ActionIcon size="sm" variant="subtle" onClick={() => setEditing(key)}><IconPencil size={14} /></ActionIcon></Tooltip>
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                )
              })
              return [field, ...groups]
            })}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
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
