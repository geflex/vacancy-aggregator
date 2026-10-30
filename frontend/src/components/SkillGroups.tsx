import { ActionIcon, Autocomplete, Button, Group, NumberInput, Stack, Text, Tooltip } from '@mantine/core'
import { IconAlertTriangle, IconArrowsExchange, IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useState } from 'react'

import type { Skill } from '../api/types'
import { formatSkill } from '../lib/format'
import { skillSpans, valueSpans } from '../lib/pick'
import { skillKey, useKnownSkillNames } from '../lib/skills'
import type { Span } from '../lib/textmap'
import { normalizeFragment, overlaps, within } from '../lib/textmap'
import { EditorButtons, useEditorKeys, usePickMode } from './EditorParts'
import type { Pick } from './Picker'
import { usePicker } from './Picker'
import { AddToRegistry } from './SkillDialogs'

/** «Обязательные» and «Будет плюсом» instead of the `optional` checkbox (spec 008 §5). */
export type SkillGroup = 'required' | 'optional'

export const GROUP_LABELS: Record<SkillGroup, string> = { required: 'обязательные', optional: 'будет плюсом' }

export const inGroup = (skill: Skill, group: SkillGroup) => !!skill.optional === (group === 'optional')

const other = (group: SkillGroup): SkillGroup => (group === 'optional' ? 'required' : 'optional')

const withGroup = (skill: Skill, group: SkillGroup): Skill => ({ ...skill, optional: group === 'optional' ? true : undefined })

/** The group's skills; the ones found in the text dimmed (spec 007 §3.1). */
export function SkillsValue({ skills }: { skills: Skill[] }) {
  if (!skills.length) return <Text size="sm" c="dimmed">—</Text>
  return (
    <Text size="sm">
      {skills.map((skill, i) => (
        <span key={i}>
          {i > 0 && ', '}
          {skill.extracted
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

/** What a selection changed: undone by the next selection without Shift (spec 008 §5.2). */
interface Applied {
  name: string
  /** The skill before; null — it was added. */
  prev: Skill | null
}

const indexOf = (skills: Skill[], name: string) => skills.findIndex((s) => skillKey(s.name) === skillKey(name))

function revert(skills: Skill[], applied: Applied[]): Skill[] {
  let list = [...skills]
  for (const { name, prev } of [...applied].reverse()) {
    const i = indexOf(list, name)
    if (i < 0) continue
    list = prev === null ? list.filter((_, j) => j !== i) : list.map((s, j) => (j === i ? { ...s, optional: prev.optional } : s))
  }
  return list
}

/** Add the skill to the group or move it there; null — it already was there. */
function put(skills: Skill[], name: string, group: SkillGroup): { skills: Skill[]; prev: Skill | null } | null {
  const i = indexOf(skills, name)
  if (i < 0) return { skills: [...skills, withGroup({ name }, group)], prev: null }
  if (inGroup(skills[i], group)) return null
  return { skills: skills.map((s, j) => (j === i ? withGroup(s, group) : s)), prev: skills[i] }
}

/**
 * One group of the skills (spec 008 §5.2): the rows, «+ навык», skills of the registry from a
 * selection in the description added or moved here, Shift adds another fragment.
 */
export function SkillGroupEditor({ initial, group, suggestions, onSave, onCancel }: {
  initial: Skill[]
  group: SkillGroup
  suggestions: string[]
  onSave: (skills: Skill[]) => void
  onCancel: () => void
}) {
  const known = useKnownSkillNames()
  const picker = usePicker()
  const text = picker?.map?.text ?? ''
  const mentions = picker?.mentions ?? []
  const [skills, setSkills] = useState<Skill[]>(initial.map((s) => ({ ...s, extracted: undefined })))
  const [applied, setApplied] = useState<Applied[]>([])
  const [fragments, setFragments] = useState<Span[]>([])
  // The row whose name a pick fills: the last focused name.
  const [target, setTarget] = useState<number | null>(null)
  const [hint, setHint] = useState<string | null>(null)

  const save = () => onSave(cleanSkills(skills))
  useEditorKeys(save, onCancel)

  const skillMentions = (span: Span, inside: (m: Span, s: Span) => boolean) => [
    ...new Set(mentions.filter((m) => m.field === 'skills' && inside([m.start, m.end], span)).map((m) => m.value)),
  ]

  const onPick = (pick: Pick) => {
    setHint(null)
    if (target !== null && skills[target]) {
      setSkills(skills.map((s, j) => (j === target ? { ...s, name: normalizeFragment(pick.text) } : s)))
      return
    }
    if (pick.word) {
      let list = skills
      for (const name of skillMentions(pick.span, overlaps)) list = put(list, name, group)?.skills ?? list
      setSkills(list)
      return
    }
    const names = skillMentions(pick.span, within)
    let list = pick.shift ? skills : revert(skills, applied)
    const log = pick.shift ? [...applied] : []
    for (const name of names) {
      const result = put(list, name, group)
      if (!result) continue
      list = result.skills
      if (!log.some((a) => skillKey(a.name) === skillKey(name))) log.push({ name, prev: result.prev })
    }
    setSkills(list)
    setApplied(log)
    setFragments(pick.shift ? [...fragments, pick.span] : [pick.span])
    if (!names.length) setHint('в выделенном навыков из реестра нет')
  }

  const rows = skills.map((s, i) => [s, i] as const).filter(([s]) => inGroup(s, group))
  usePickMode(`skills:${group}`, onPick, valueSpans('skills', rows.map(([s]) => s), text, mentions))
  const setLayer = picker?.setLayer
  // The fragments stay highlighted while the group is edited.
  const fragmentsKey = JSON.stringify(fragments)
  useEffect(() => {
    setLayer?.('picked', JSON.parse(fragmentsKey))
    return () => {
      setLayer?.('picked', [])
      setLayer?.('outside', [])
    }
  }, [setLayer, fragmentsKey])

  /** Mentions outside the selected fragments of a skill a selection moved here (§5.3). */
  const outside = (name: string): Span[] =>
    fragments.length && applied.some((a) => skillKey(a.name) === skillKey(name))
      ? skillSpans(name, text, mentions).filter((m) => !fragments.some((f) => overlaps(m, f)))
      : []

  const update = (i: number, patch: Partial<Skill>) => setSkills(skills.map((s, j) => (j === i ? { ...s, ...patch } : s)))
  return (
    <Stack gap={4}>
      {rows.map(([skill, i]) => {
        const elsewhere = outside(skill.name)
        return (
          <Group key={i} gap={4} wrap="nowrap">
            <Autocomplete size="xs" flex={1} data={suggestions} value={skill.name} limit={20} autoFocus={i === target && !skill.name}
              onChange={(name) => update(i, { name })} onFocus={() => setTarget(i)} placeholder="навык" />
            <NumberInput size="xs" w={70} min={0} placeholder="лет" value={skill.min_years ?? ''} onFocus={() => setTarget(null)}
              onChange={(v) => update(i, { min_years: v === '' ? undefined : Number(v) })} />
            {elsewhere.length > 0 && (
              <Tooltip label="Упоминается и вне выделения">
                <ActionIcon size="sm" variant="subtle" color="orange" onMouseEnter={() => setLayer?.('outside', elsewhere)} onMouseLeave={() => setLayer?.('outside', [])}>
                  <IconAlertTriangle size={14} />
                </ActionIcon>
              </Tooltip>
            )}
            {known && skill.name.trim() && !known.has(skillKey(skill.name)) && <AddToRegistry name={skill.name.trim()} />}
            <Tooltip label={`Перенести в «${GROUP_LABELS[other(group)]}»`}>
              <ActionIcon size="sm" variant="subtle" onClick={() => (setLayer?.('outside', []), update(i, withGroup(skill, other(group))))}>
                <IconArrowsExchange size={14} />
              </ActionIcon>
            </Tooltip>
            <ActionIcon size="sm" variant="subtle" color="gray" onClick={() => (setTarget(null), setSkills(skills.filter((_, j) => j !== i)))}>
              <IconTrash size={14} />
            </ActionIcon>
          </Group>
        )
      })}
      {hint && <Text size="xs" c="orange.7">{hint}</Text>}
      <Group gap={4} justify="space-between">
        <Button size="compact-xs" variant="subtle" leftSection={<IconPlus size={12} />}
          onClick={() => (setTarget(skills.length), setSkills([...skills, withGroup({ name: '' }, group)]))}>
          навык
        </Button>
        <Group gap={4}><EditorButtons onSave={save} onCancel={onCancel} /></Group>
      </Group>
    </Stack>
  )
}
