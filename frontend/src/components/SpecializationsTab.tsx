import { ActionIcon, Alert, Badge, Button, Card, Group, Menu, Modal, Progress, Select, Stack, Table, Text, TextInput, Title, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconDots, IconPencil, IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'

import { useEditSpecialization, useInvalidateVacancies, useSpecializations, useUnmatchedTitles } from '../api/hooks'
import type { SpecializationEntry } from '../api/types'
import { skillKey } from '../lib/skills'
import { SaveErrors } from './SettingsForm'
import { SynonymsInput } from './SkillDialogs'
import { SubmitButton } from './SubmitButton'
import { CountSortHeader } from './CountSortHeader'
import { sortByCount, useCountOrder } from '../lib/tableSort'
import { useSpecializationFilter } from '../lib/synonyms'
import { useDiscardGuard } from '../lib/unsaved'
import { QueryStatus } from './QueryStatus'

const UNMATCHED_SHOWN = 50

const entryOf = ({ name, synonyms, fallback }: SpecializationEntry): SpecializationEntry => ({ name, synonyms, fallback })

function useReload(edit: ReturnType<typeof useEditSpecialization>) {
  const specializations = useSpecializations()
  return async () => {
    edit.reset()
    await specializations.refetch()
  }
}

/** Settings → «Специализации»: the registry and titles without a specialization (spec 013 §4.2). */
export function SpecializationsTab() {
  const specializations = useSpecializations()
  const unmatched = useUnmatchedTitles()
  const edit = useEditSpecialization()
  const reload = useReload(edit)
  const invalidate = useInvalidateVacancies()
  const [q, setQ] = useState('')
  const sort = useCountOrder()
  const [unmatchedLimit, setUnmatchedLimit] = useState(UNMATCHED_SHOWN)
  const [dialog, setDialog] = useState<
    { kind: 'entry'; editing?: SpecializationEntry; initial?: Partial<SpecializationEntry> } | { kind: 'synonym'; title: string } | null
  >(null)

  // The feed and the facets follow once the background re-extraction is done.
  const stale = specializations.data?.stale ?? 0
  const refetchUnmatched = unmatched.refetch
  const wasStale = useRef(false)
  useEffect(() => {
    if (wasStale.current && stale === 0) {
      invalidate()
      void refetchUnmatched()
    }
    wasStale.current = stale > 0
  }, [stale, invalidate, refetchUnmatched])

  if (specializations.data === undefined) return <QueryStatus query={specializations} />
  const data = specializations.data
  const needle = skillKey(q)
  const shown = sortByCount(
    data.specializations.filter((s) => !needle || [s.name, ...s.synonyms, ...s.fallback].some((x) => skillKey(x).includes(needle))),
    sort.order,
    (s) => s.vacancies,
  )
  const remove = (s: SpecializationEntry) =>
    modals.openConfirmModal({
      title: `Удалить специализацию «${s.name}» из реестра?`,
      children: <Text size="sm">Она пропадёт у вакансий, где была найдена в названии; ручные значения останутся.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => edit.mutate({ op: 'delete', name: s.name }),
    })
  const chips = (items: string[], color: string) =>
    items.map((x) => <Badge key={x} size="sm" variant="light" color={x.startsWith('/') ? 'grape' : color} tt="none">{x}</Badge>)

  return (
    <Stack>
      <Text size="sm" c="dimmed">
        Реестр — {data.path}. Специализация ищется только в названии вакансии. Каждое изменение сохраняется в файл
        сразу; вакансии переизвлекаются в фоне.
      </Text>
      {data.errors.length > 0 && (
        <Alert color="red" title="specializations.yaml с ошибками — используется прежний реестр, правки из UI недоступны">
          {data.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      <SaveErrors error={edit.error} onReload={reload} />
      {stale > 0 && (
        <Stack gap={4}>
          <Text size="sm">Переизвлечение: {data.total - stale} из {data.total}</Text>
          <Progress value={(100 * (data.total - stale)) / Math.max(data.total, 1)} animated />
        </Stack>
      )}
      <Card withBorder>
        <Group justify="space-between" mb="sm">
          <Title order={5}>Специализации ({data.specializations.length})</Title>
          <Group gap="xs">
            <TextInput size="xs" placeholder="Поиск по названию и синонимам" value={q} onChange={(e) => setQ(e.currentTarget.value)} w={260} />
            <Button size="xs" leftSection={<IconPlus size={14} />} onClick={() => setDialog({ kind: 'entry' })}>Специализация</Button>
          </Group>
        </Group>
        <Table.ScrollContainer minWidth={640}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={200}>Название</Table.Th>
                <Table.Th>Синонимы</Table.Th>
                <Table.Th>По умолчанию</Table.Th>
                <CountSortHeader order={sort.order} onCycle={sort.cycle} />
                <Table.Th w={70} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {shown.map((s) => (
                <Table.Tr key={s.name}>
                  <Table.Td><Text size="sm">{s.name}</Text></Table.Td>
                  <Table.Td><Group gap={4}>{chips(s.synonyms, 'blue')}</Group></Table.Td>
                  <Table.Td><Group gap={4}>{chips(s.fallback, 'gray')}</Group></Table.Td>
                  <Table.Td ta="right"><Text size="sm">{s.vacancies}</Text></Table.Td>
                  <Table.Td>
                    <Group gap={2} justify="end" wrap="nowrap">
                      <Tooltip label="Изменить"><ActionIcon size="sm" variant="subtle" onClick={() => setDialog({ kind: 'entry', editing: entryOf(s) })}><IconPencil size={14} /></ActionIcon></Tooltip>
                      <Tooltip label="Удалить"><ActionIcon size="sm" variant="subtle" color="red" onClick={() => remove(s)}><IconTrash size={14} /></ActionIcon></Tooltip>
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
              {!shown.length && (
                <Table.Tr><Table.Td colSpan={5}><Text size="sm" c="dimmed" ta="center" py="md">Ничего не найдено</Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>
      <Card withBorder>
        <Title order={5}>Без специализации ({unmatched.data?.length ?? '…'})</Title>
        <Text size="sm" c="dimmed" mb="sm">Названия вакансий, в которых специализация не нашлась, — по числу вакансий.</Text>
        <Table.ScrollContainer minWidth={480}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Tbody>
              {(unmatched.data ?? []).slice(0, unmatchedLimit).map((u) => (
                <Table.Tr key={u.title}>
                  <Table.Td><Text size="sm">{u.title}</Text></Table.Td>
                  <Table.Td w={90} ta="right"><Text size="sm">{u.vacancies}</Text></Table.Td>
                  <Table.Td w={50}>
                    <Menu position="bottom-end">
                      <Menu.Target><ActionIcon size="sm" variant="subtle"><IconDots size={14} /></ActionIcon></Menu.Target>
                      <Menu.Dropdown>
                        <Menu.Item onClick={() => setDialog({ kind: 'synonym', title: u.title })}>Синонимом к …</Menu.Item>
                        <Menu.Item onClick={() => setDialog({ kind: 'entry', initial: { name: u.title } })}>Добавить как специализацию</Menu.Item>
                      </Menu.Dropdown>
                    </Menu>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
        {(unmatched.data?.length ?? 0) > unmatchedLimit && (
          <Button size="xs" variant="subtle" mt="xs" onClick={() => setUnmatchedLimit((n) => n + UNMATCHED_SHOWN)}>Показать ещё</Button>
        )}
      </Card>
      {dialog?.kind === 'entry' && (
        <EntryForm onClose={() => setDialog(null)} editing={dialog.editing} initial={dialog.initial} />
      )}
      {dialog?.kind === 'synonym' && <SynonymForm title={dialog.title} onClose={() => setDialog(null)} />}
    </Stack>
  )
}

/** A registry item: name, synonyms and `fallback` ones (`/regex/` too). */
function EntryForm({ onClose, editing, initial }: {
  onClose: () => void
  editing?: SpecializationEntry
  initial?: Partial<SpecializationEntry>
}) {
  const start = editing ?? initial
  const [name, setName] = useState(start?.name ?? '')
  const [synonyms, setSynonyms] = useState<string[]>(start?.synonyms ?? [])
  const [fallback, setFallback] = useState<string[]>(start?.fallback ?? [])
  const dirty = name !== (start?.name ?? '')
    || JSON.stringify(synonyms) !== JSON.stringify(start?.synonyms ?? [])
    || JSON.stringify(fallback) !== JSON.stringify(start?.fallback ?? [])
  const close = useDiscardGuard(dirty, onClose, { text: 'Изменения специализации не сохранены.' })
  const edit = useEditSpecialization()
  const reload = useReload(edit)
  const specialization = { name: name.trim(), synonyms, fallback }
  const save = () =>
    edit.mutate(editing ? { op: 'update', name: editing.name, specialization } : { op: 'add', specialization }, { onSuccess: onClose })
  return (
    <Modal opened onClose={close} size="lg" title={editing ? `Специализация «${editing.name}»` : 'Новая специализация'}>
      <Stack gap="sm">
        <SaveErrors error={edit.error} onReload={reload} />
        <TextInput label="Каноническое название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)} />
        <SynonymsInput value={synonyms} onChange={setSynonyms} description="Ищутся в названии вакансии." />
        <SynonymsInput label="По умолчанию" value={fallback} onChange={setFallback}
          description={<>Ищутся, только если в названии не нашлось ни одной другой специализации: «Python Developer» → Backend,
            но «Python Developer (ML)» → только AI/ML. Само название здесь не ищется.</>} />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton loading={edit.isPending} disabled={!specialization.name} onClick={save}>Сохранить</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}

/** A fragment of a title (the whole one by default) as a synonym of a chosen specialization. */
function SynonymForm({ title, onClose }: { title: string; onClose: () => void }) {
  const specializationFilter = useSpecializationFilter()
  const entries = useSpecializations().data?.specializations ?? []
  const [synonym, setSynonym] = useState(title)
  const [target, setTarget] = useState<string | null>(null)
  const edit = useEditSpecialization()
  const reload = useReload(edit)
  const close = useDiscardGuard(synonym !== title || target !== null, onClose, { text: 'Синоним не добавлен.' })
  const save = () => {
    const entry = entries.find((s) => s.name === target)
    if (!entry) return
    const own = entryOf(entry)
    edit.mutate(
      { op: 'update', name: entry.name, specialization: { ...own, synonyms: [...own.synonyms, synonym.trim()] } },
      { onSuccess: onClose },
    )
  }
  return (
    <Modal opened onClose={close} title="Синоним специализации" size="lg">
      <Stack gap="sm">
        <SaveErrors error={edit.error} onReload={reload} />
        <TextInput label="Синоним" value={synonym} onChange={(e) => setSynonym(e.currentTarget.value)}
          description="Оставьте в названии только то, что говорит о специализации, — например, «инженер-программист»" />
        <Select label="Специализация" searchable filter={specializationFilter} data-autofocus data={entries.map((s) => s.name)} value={target} onChange={setTarget}
          nothingFoundMessage="Нет такой специализации" />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton loading={edit.isPending} disabled={!target || !synonym.trim()} onClick={save}>Добавить синоним</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}
