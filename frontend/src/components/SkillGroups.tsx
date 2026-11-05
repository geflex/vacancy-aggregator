import { ActionIcon, Autocomplete, Button, Group, NumberInput, Stack, Text, Tooltip } from '@mantine/core'
import { IconArrowsExchange, IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'

import type { Mention, Skill } from '../api/types'
import { formatSkill } from '../lib/format'
import { valueSpans } from '../lib/pick'
import { skillKey, useKnownSkillNames } from '../lib/skills'
import { normalizeFragment } from '../lib/textmap'
import { EDITOR_ROOT, EditorButtons, useEditorKeys, usePickMode } from './EditorParts'
import type { Pick } from './Picker'
import { usePicker } from './Picker'
import { AddToRegistry } from './SkillDialogs'
import { useSkillFilter } from '../lib/synonyms'

/** «Обязательные» and «Будет плюсом» instead of the `optional` checkbox (spec 008 §5). */
export type SkillGroup = 'required' | 'optional'

export const GROUP_LABELS: Record<SkillGroup, string> = { required: 'обязательные', optional: 'будет плюсом' }

export const inGroup = (skill: Skill, group: SkillGroup) => !!skill.optional === (group === 'optional')

const other = (group: SkillGroup): SkillGroup => (group === 'optional' ? 'required' : 'optional')

const withGroup = (skill: Skill, group: SkillGroup): Skill => ({ ...skill, optional: group === 'optional' ? true : undefined })

/**
 * The group's skills; the ones found in the text dimmed (spec 007 §3.1); `moved` — moved here from
 * the other group in its open editor, not saved yet (spec 008 §5.2, B67).
 */
export function SkillsValue({ skills, moved }: { skills: Skill[]; moved?: Set<string> }) {
  if (!skills.length) return <Text size="sm" c="dimmed">—</Text>
  return (
    <Text size="sm">
      {skills.map((skill, i) => (
        <span key={i}>
          {i > 0 && ', '}
          {moved?.has(skillKey(skill.name))
            ? <Text span size="sm" c="orange.7" title="Перенесён, не сохранено">{formatSkill({ ...skill, optional: undefined })}</Text>
            : skill.extracted
              ? <Text span size="sm" c="dimmed" title="Найдено в тексте">{formatSkill({ ...skill, optional: undefined })}</Text>
              : formatSkill({ ...skill, optional: undefined })}
        </span>
      ))}
    </Text>
  )
}

/** Drop empty names and unset keys so the API validation passes. */
export function cleanSkills(skills: Skill[]): Skill[] {
  return skills
    .filter((s) => s.name.trim())
    .map((s) => ({
      name: s.name.trim(),
      ...(s.min_years != null ? { min_years: s.min_years } : {}),
      ...(s.optional ? { optional: true } : {}),
    }))
}

const indexOf = (skills: Skill[], name: string) => skills.findIndex((s) => skillKey(s.name) === skillKey(name))

/** Add the skill to the group or move it there; null — it already was there. */
function put(skills: Skill[], name: string, group: SkillGroup): Skill[] | null {
  const i = indexOf(skills, name)
  if (i < 0) return [...skills, withGroup({ name }, group)]
  if (inGroup(skills[i], group)) return null
  return skills.map((s, j) => (j === i ? withGroup(s, group) : s))
}

/**
 * The skill a pick names (spec 008 §5.2): the registry's skill mentioned around the clicked word
 * or exactly at the selected fragment — the longest such mention; otherwise the text as is.
 */
function pickedSkill(pick: Pick, mentions: Mention[]): string {
  const [start, end] = pick.span
  const found = mentions
    .filter((m) => m.field === 'skills' && (pick.word ? m.start <= start && end <= m.end : m.start === start && m.end === end))
    .sort((a, b) => b.end - b.start - (a.end - a.start))
  return found[0]?.value ?? normalizeFragment(pick.text)
}

/**
 * One group of the skills (spec 008 §5.2): the rows, «+ навык»; each word clicked or fragment
 * selected in the description adds one skill here or moves it from the other group.
 */
export function SkillGroupEditor({ initial, group, suggestions, onDraft, onSave, onCancel }: {
  initial: Skill[]
  group: SkillGroup
  suggestions: string[]
  /** Every change of the list (both groups): the other group's row shows it at once (B67). */
  onDraft?: (skills: Skill[]) => void
  onSave: (skills: Skill[]) => void
  onCancel: () => void
}) {
  const skillFilter = useSkillFilter()
  const known = useKnownSkillNames()
  const picker = usePicker()
  const text = picker?.map?.text ?? ''
  const mentions = picker?.mentions ?? []
  const [skills, setList] = useState<Skill[]>(initial.map((s) => ({ ...s, extracted: undefined })))
  const setSkills = (next: Skill[]) => {
    setList(next)
    onDraft?.(next)
  }
  // The empty row «+ навык» added: its name gets the focus.
  const [added, setAdded] = useState<number | null>(null)
  const [hint, setHint] = useState<string | null>(null)

  const save = () => onSave(cleanSkills(skills))
  // A suggestion chosen in a name (a click or Enter) only fills it in; the next Enter saves (008 §5.2, B60).
  useEditorKeys(save, onCancel)

  const onPick = (pick: Pick) => {
    const name = pickedSkill(pick, mentions)
    if (!name) return
    const list = put(skills, name, group)
    setHint(list ? null : `уже в списке: ${name}`)
    if (list) setSkills(list)
  }

  const rows = skills.map((s, i) => [s, i] as const).filter(([s]) => inGroup(s, group))
  usePickMode(`skills:${group}`, onPick, valueSpans('skills', rows.map(([s]) => s), text, mentions))

  const update = (i: number, patch: Partial<Skill>) => setSkills(skills.map((s, j) => (j === i ? { ...s, ...patch } : s)))
  return (
    <Stack gap={4} {...EDITOR_ROOT}>
      {rows.map(([skill, i]) => (
        <Group key={i} gap={4} wrap="nowrap">
          <Autocomplete size="xs" flex={1} data={suggestions} filter={skillFilter} value={skill.name} limit={20} autoFocus={i === added}
            onChange={(name) => update(i, { name })} placeholder="навык" />
          <NumberInput size="xs" w={70} min={0} placeholder="лет" value={skill.min_years ?? ''}
            onChange={(v) => update(i, { min_years: v === '' ? undefined : Number(v) })} />
          {known && skill.name.trim() && !known.has(skillKey(skill.name)) && <AddToRegistry name={skill.name.trim()} />}
          <Tooltip label={`Перенести в «${GROUP_LABELS[other(group)]}»`}>
            <ActionIcon size="sm" variant="subtle" onClick={() => update(i, withGroup(skill, other(group)))}>
              <IconArrowsExchange size={14} />
            </ActionIcon>
          </Tooltip>
          <ActionIcon size="sm" variant="subtle" color="gray" onClick={() => (setAdded(null), setSkills(skills.filter((_, j) => j !== i)))}>
            <IconTrash size={14} />
          </ActionIcon>
        </Group>
      ))}
      {hint && <Text size="xs" c="orange.7">{hint}</Text>}
      <Group gap={4} justify="space-between">
        <Button size="compact-xs" variant="subtle" leftSection={<IconPlus size={12} />}
          onClick={() => (setAdded(skills.length), setSkills([...skills, withGroup({ name: '' }, group)]))}>
          навык
        </Button>
        <Group gap={4}><EditorButtons onSave={save} onCancel={onCancel} /></Group>
      </Group>
    </Stack>
  )
}
