import { ActionIcon, Button, Checkbox, Group, Menu, Modal, Pill, Select, Stack, Text, TextInput, Tooltip } from '@mantine/core'
import { IconBook2 } from '@tabler/icons-react'
import { useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'

import { useEditSkill, useSkills } from '../api/hooks'
import type { SkillEntry } from '../api/types'
import { skillEntry } from '../lib/skills'
import { SaveErrors } from './SettingsForm'
import { SubmitButton } from './SubmitButton'
import { useSkillFilter } from '../lib/synonyms'
import { useDiscardGuard } from '../lib/unsaved'

function useReload(edit: ReturnType<typeof useEditSkill>) {
  const skills = useSkills()
  return async () => {
    edit.reset()
    await skills.refetch()
  }
}

type SkillModalProps = {
  opened: boolean
  onClose: () => void
  /** Editing this skill; otherwise a new one starting from `initial`. */
  editing?: SkillEntry
  initial?: Partial<SkillEntry>
}

/**
 * Synonyms as chips; a click on a chip puts it into the input to fix or copy, Enter brings it
 * back, Esc or leaving the input without Enter — the original (spec 007 §4). Commas do not
 * split: regexes have them.
 */
export function SynonymsInput({ value, onChange, label = 'Синонимы', description }: {
  value: string[]
  onChange: (v: string[]) => void
  label?: string
  /** Shown before the common hint on synonyms. */
  description?: ReactNode
}) {
  const [draft, setDraft] = useState('')
  // The synonym being fixed and where it was.
  const [original, setOriginal] = useState<{ text: string; at: number } | null>(null)
  const insert = (list: string[], text: string, at: number) => [...list.slice(0, at), text, ...list.slice(at)]
  const commit = () => {
    const text = draft.trim()
    const rest = value.filter((x) => x.toLowerCase() !== text.toLowerCase())
    if (text) onChange(original ? insert(rest, text, Math.min(original.at, rest.length)) : [...rest, text])
    else if (original) onChange(insert(value, original.text, original.at))
    setDraft('')
    setOriginal(null)
  }
  const restore = () => {
    if (original) onChange(insert(value, original.text, original.at))
    setDraft('')
    setOriginal(null)
  }
  const edit = (i: number) => {
    if (original) return
    setOriginal({ text: value[i], at: i })
    setDraft(value[i])
    onChange(value.filter((_, j) => j !== i))
  }
  return (
    <Stack gap={6}>
      <TextInput label={label} value={draft} onChange={(e) => setDraft(e.currentTarget.value)}
        placeholder={original ? 'Enter — сохранить синоним, Esc — вернуть как было' : 'Enter — добавить'}
        description={<>
          {description} Без учёта регистра, в тексте — отдельным словом. <b>/…/</b> — регулярное выражение с учётом регистра
          ((?i) — без); с ним само название в тексте не ищется. Регулярка ищется <b>без границ слов</b>: если
          нужны — задайте явно, например <code>/(?i)\b(ии|llm)\s*-?\s*агент/</code>. Клик по синониму — исправить.
        </>}
        // Esc while fixing a synonym restores it, the dialog stays open.
        data-mantine-stop-propagation={original ? 'true' : undefined}
        onBlur={() => original && restore()}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
            // The dialog saves right after: the typed synonym goes in first.
            flushSync(commit)
          } else if (e.key === 'Enter') {
            e.preventDefault()
            commit()
          } else if (e.key === 'Escape' && original) {
            restore()
          }
        }} />
      {value.length > 0 && (
        <Pill.Group>
          {value.map((x, i) => (
            <Pill key={x} withRemoveButton onRemove={() => onChange(value.filter((_, j) => j !== i))}
              // Keep the focus in the input: a synonym being fixed is not lost on blur.
              onMouseDown={(e) => original && e.preventDefault()}
              onClick={(e) => !(e.target as Element).closest('button') && edit(i)} style={{ cursor: 'pointer' }} title="Исправить">
              {x}
            </Pill>
          ))}
        </Pill.Group>
      )}
    </Stack>
  )
}

/** A registry item: name, synonyms (`/regex/` too), «не навык». */
export function SkillModal({ opened, onClose, editing, initial }: SkillModalProps) {
  if (!opened) return null
  return <SkillForm onClose={onClose} editing={editing} initial={initial} />
}

function SkillForm({ onClose, editing, initial }: Omit<SkillModalProps, 'opened'>) {
  const start = editing ?? initial
  const [name, setName] = useState(start?.name ?? '')
  const [synonyms, setSynonyms] = useState<string[]>(start?.synonyms ?? [])
  const [notSkill, setNotSkill] = useState(start?.not_skill ?? false)
  const dirty = name !== (start?.name ?? '') || notSkill !== (start?.not_skill ?? false)
    || JSON.stringify(synonyms) !== JSON.stringify(start?.synonyms ?? [])
  const close = useDiscardGuard(dirty, onClose, { text: 'Изменения навыка не сохранены.' })
  const edit = useEditSkill()
  const reload = useReload(edit)
  const skill = { name: name.trim(), synonyms, not_skill: notSkill }
  const save = () =>
    edit.mutate(editing ? { op: 'update', name: editing.name, skill } : { op: 'add', skill }, { onSuccess: onClose })
  return (
    <Modal opened onClose={close} title={editing ? `Навык «${editing.name}»` : 'Новый навык'} size="lg">
      <Stack gap="sm">
        <SaveErrors error={edit.error} onReload={reload} />
        <TextInput label="Каноническое название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)} />
        <SynonymsInput value={synonyms} onChange={setSynonyms} />
        <Checkbox label="Не навык — выкидывать из навыков площадок (например, «Английский язык»)" checked={notSkill}
          onChange={(e) => setNotSkill(e.currentTarget.checked)} />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton loading={edit.isPending} disabled={!skill.name} onClick={save}>Сохранить</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}

/** Add `synonym` to a skill chosen from the registry. */
export function SynonymModal({ synonym, opened, onClose }: { synonym: string; opened: boolean; onClose: () => void }) {
  if (!opened) return null
  return <SynonymForm synonym={synonym} onClose={onClose} />
}

function SynonymForm({ synonym, onClose }: { synonym: string; onClose: () => void }) {
  const skillFilter = useSkillFilter()
  const skills = useSkills().data?.skills ?? []
  const [target, setTarget] = useState<string | null>(null)
  const edit = useEditSkill()
  const reload = useReload(edit)
  const close = useDiscardGuard(!!target, onClose, { text: 'Синоним не добавлен.' })
  const save = () => {
    const skill = skills.find((s) => s.name === target)
    if (!skill) return
    const entry = skillEntry(skill)
    edit.mutate({ op: 'update', name: skill.name, skill: { ...entry, synonyms: [...entry.synonyms, synonym] } }, { onSuccess: onClose })
  }
  return (
    <Modal opened onClose={close} title={`«${synonym}» — синоним навыка`}>
      <Stack gap="sm">
        <SaveErrors error={edit.error} onReload={reload} />
        <Select label="Навык" searchable filter={skillFilter} data-autofocus data={skills.map((s) => s.name)} value={target} onChange={setTarget}
          nothingFoundMessage="Нет такого навыка" />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton loading={edit.isPending} disabled={!target} onClick={save}>Добавить синоним</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}

/** «Добавить в реестр» for a skill name the registry does not know (spec 007 §4). */
export function AddToRegistry({ name }: { name: string }) {
  const [dialog, setDialog] = useState<'skill' | 'synonym' | null>(null)
  return (
    <>
      <Menu position="bottom-end" withinPortal>
        <Menu.Target>
          <Tooltip label="Нет в реестре навыков — добавить">
            <ActionIcon size="sm" variant="subtle" color="yellow"><IconBook2 size={14} /></ActionIcon>
          </Tooltip>
        </Menu.Target>
        <Menu.Dropdown>
          <Menu.Label><Text size="xs" maw={220} truncate>«{name}» в реестр навыков</Text></Menu.Label>
          <Menu.Item onClick={() => setDialog('skill')}>Новый навык</Menu.Item>
          <Menu.Item onClick={() => setDialog('synonym')}>Синоним к …</Menu.Item>
        </Menu.Dropdown>
      </Menu>
      <SkillModal opened={dialog === 'skill'} onClose={() => setDialog(null)} initial={{ name }} />
      <SynonymModal opened={dialog === 'synonym'} onClose={() => setDialog(null)} synonym={name} />
    </>
  )
}
