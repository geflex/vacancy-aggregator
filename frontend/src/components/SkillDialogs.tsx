import { ActionIcon, Button, Checkbox, Group, Menu, Modal, Select, Stack, TagsInput, Text, TextInput, Tooltip } from '@mantine/core'
import { IconBook2 } from '@tabler/icons-react'
import { useState } from 'react'

import { useEditSkill, useSkills } from '../api/hooks'
import type { SkillEntry } from '../api/types'
import { skillEntry } from '../lib/skills'
import { SaveErrors } from './SettingsForm'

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

/** A registry item: name, synonyms (`/regex/` too), «не навык». */
export function SkillModal({ opened, onClose, editing, initial }: SkillModalProps) {
  return (
    <Modal opened={opened} onClose={onClose} title={editing ? `Навык «${editing.name}»` : 'Новый навык'} size="lg">
      <SkillForm onClose={onClose} editing={editing} initial={initial} />
    </Modal>
  )
}

function SkillForm({ onClose, editing, initial }: Omit<SkillModalProps, 'opened'>) {
  const start = editing ?? initial
  const [name, setName] = useState(start?.name ?? '')
  const [synonyms, setSynonyms] = useState<string[]>(start?.synonyms ?? [])
  const [notSkill, setNotSkill] = useState(start?.not_skill ?? false)
  const edit = useEditSkill()
  const reload = useReload(edit)
  const skill = { name: name.trim(), synonyms, not_skill: notSkill }
  const save = () =>
    edit.mutate(editing ? { op: 'update', name: editing.name, skill } : { op: 'add', skill }, { onSuccess: onClose })
  return (
    <Stack gap="sm">
      <SaveErrors error={edit.error} onReload={reload} />
      <TextInput label="Каноническое название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)} />
      <TagsInput label="Синонимы" value={synonyms} onChange={setSynonyms} placeholder="Enter — добавить"
        description="Без учёта регистра, в тексте — отдельным словом. /…/ — регулярное выражение с учётом регистра ((?i) — без); с ним само название в тексте не ищется." />
      <Checkbox label="Не навык — выкидывать из навыков площадок (например, «Английский язык»)" checked={notSkill}
        onChange={(e) => setNotSkill(e.currentTarget.checked)} />
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <Button loading={edit.isPending} disabled={!skill.name} onClick={save}>Сохранить</Button>
      </Group>
    </Stack>
  )
}

/** Add `synonym` to a skill chosen from the registry. */
export function SynonymModal({ synonym, opened, onClose }: { synonym: string; opened: boolean; onClose: () => void }) {
  return (
    <Modal opened={opened} onClose={onClose} title={`«${synonym}» — синоним навыка`}>
      <SynonymForm synonym={synonym} onClose={onClose} />
    </Modal>
  )
}

function SynonymForm({ synonym, onClose }: { synonym: string; onClose: () => void }) {
  const skills = useSkills().data?.skills ?? []
  const [target, setTarget] = useState<string | null>(null)
  const edit = useEditSkill()
  const reload = useReload(edit)
  const save = () => {
    const skill = skills.find((s) => s.name === target)
    if (!skill) return
    const entry = skillEntry(skill)
    edit.mutate({ op: 'update', name: skill.name, skill: { ...entry, synonyms: [...entry.synonyms, synonym] } }, { onSuccess: onClose })
  }
  return (
    <Stack gap="sm">
      <SaveErrors error={edit.error} onReload={reload} />
      <Select label="Навык" searchable data-autofocus data={skills.map((s) => s.name)} value={target} onChange={setTarget}
        nothingFoundMessage="Нет такого навыка" />
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <Button loading={edit.isPending} disabled={!target} onClick={save}>Добавить синоним</Button>
      </Group>
    </Stack>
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
