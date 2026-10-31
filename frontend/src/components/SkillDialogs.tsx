import { ActionIcon, Button, Checkbox, Group, Menu, Modal, MultiSelect, Pill, Select, Stack, Text, TextInput, Tooltip } from '@mantine/core'
import { IconArrowDown, IconArrowUp, IconBook2, IconPlus, IconTrash } from '@tabler/icons-react'
import { useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'

import { useEditSkill, useSetCategories, useSkills } from '../api/hooks'
import type { SkillEntry } from '../api/types'
import { skillEntry, skillKey } from '../lib/skills'
import { SaveErrors } from './SettingsForm'
import { SubmitButton } from './SubmitButton'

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
  const [categories, setCategories] = useState<string[]>(start?.categories ?? [])
  const known = useSkills().data?.categories ?? []
  const edit = useEditSkill()
  const reload = useReload(edit)
  const skill = { name: name.trim(), synonyms, not_skill: notSkill, categories }
  const save = () =>
    edit.mutate(editing ? { op: 'update', name: editing.name, skill } : { op: 'add', skill }, { onSuccess: onClose })
  return (
    <Stack gap="sm">
      <SaveErrors error={edit.error} onReload={reload} />
      <TextInput label="Каноническое название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)} />
      <SynonymsInput value={synonyms} onChange={setSynonyms} />
      <MultiSelect label="Категории" data={known.map((c) => c.name)} value={categories} onChange={setCategories}
        searchable clearable description="Группы раздела «Навыки» в резюме; без категории навык там не показывается"
        nothingFoundMessage="Нет такой категории — добавьте в «Категории»" />
      <Checkbox label="Не навык — выкидывать из навыков площадок (например, «Английский язык»)" checked={notSkill}
        onChange={(e) => setNotSkill(e.currentTarget.checked)} />
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={edit.isPending} disabled={!skill.name} onClick={save}>Сохранить</SubmitButton>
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
        <SubmitButton loading={edit.isPending} disabled={!target} onClick={save}>Добавить синоним</SubmitButton>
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

type CategoryRow = { name: string; en: string; original: string | null }

/** The category list: add, rename, delete, order, English names (spec 007 §4). */
export function CategoriesModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  return (
    <Modal opened={opened} onClose={onClose} title="Категории навыков" size="lg">
      {opened && <CategoriesForm onClose={onClose} />}
    </Modal>
  )
}

function CategoriesForm({ onClose }: { onClose: () => void }) {
  const skills = useSkills()
  const initial = skills.data?.categories ?? []
  const [rows, setRows] = useState<CategoryRow[]>(() =>
    initial.map((c) => ({ name: c.name, en: c.en ?? '', original: c.name })))
  const save = useSetCategories()
  const reload = async () => {
    save.reset()
    await skills.refetch()
    onClose()
  }
  const set = (i: number, patch: Partial<CategoryRow>) => setRows((r) => r.map((row, j) => (j === i ? { ...row, ...patch } : row)))
  const move = (i: number, by: number) =>
    setRows((r) => {
      const out = [...r]
      const [row] = out.splice(i, 1)
      out.splice(i + by, 0, row)
      return out
    })
  const used = (name: string) =>
    (skills.data?.skills ?? []).filter((s) => s.categories?.some((c) => skillKey(c) === skillKey(name))).length
  const names = rows.map((r) => skillKey(r.name))
  const invalid = names.some((n, i) => !n || names.indexOf(n) !== i)
  const submit = () => {
    const renames: Record<string, string | null> = {}
    for (const c of initial) {
      const row = rows.find((r) => r.original === c.name)
      if (!row) renames[c.name] = null
      else if (row.name.trim() !== c.name) renames[c.name] = row.name.trim()
    }
    save.mutate(
      { categories: rows.map((r) => ({ name: r.name.trim(), en: r.en.trim() || null })), renames },
      { onSuccess: onClose },
    )
  }
  return (
    <Stack gap="sm">
      <SaveErrors error={save.error} onReload={reload} />
      <Text size="sm" c="dimmed">
        Порядок здесь — порядок групп в разделе «Навыки» резюме. Переименование и удаление применяются к навыкам.
      </Text>
      {rows.map((row, i) => (
        <Group key={i} gap="xs" wrap="nowrap" align="center">
          <TextInput size="xs" placeholder="Название" value={row.name} onChange={(e) => set(i, { name: e.currentTarget.value })} style={{ flex: 1 }} />
          <TextInput size="xs" placeholder="English" value={row.en} onChange={(e) => set(i, { en: e.currentTarget.value })} style={{ flex: 1 }} />
          <Text size="xs" c="dimmed" w={80}>{row.original ? `навыков: ${used(row.original)}` : 'новая'}</Text>
          <ActionIcon size="sm" variant="subtle" disabled={i === 0} onClick={() => move(i, -1)}><IconArrowUp size={14} /></ActionIcon>
          <ActionIcon size="sm" variant="subtle" disabled={i === rows.length - 1} onClick={() => move(i, 1)}><IconArrowDown size={14} /></ActionIcon>
          <ActionIcon size="sm" variant="subtle" color="red" onClick={() => setRows((r) => r.filter((_, j) => j !== i))}>
            <IconTrash size={14} />
          </ActionIcon>
        </Group>
      ))}
      <Group justify="space-between">
        <Button size="xs" variant="subtle" leftSection={<IconPlus size={14} />}
          onClick={() => setRows((r) => [...r, { name: '', en: '', original: null }])}>Категория</Button>
        <Group>
          <Button variant="subtle" onClick={onClose}>Отмена</Button>
          <SubmitButton loading={save.isPending} disabled={invalid} onClick={submit}>Сохранить</SubmitButton>
        </Group>
      </Group>
    </Stack>
  )
}
