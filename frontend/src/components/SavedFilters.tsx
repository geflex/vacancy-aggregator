import { ActionIcon, Button, Divider, Group, Modal, Popover, Stack, Text, TextInput, Tooltip, UnstyledButton } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconBookmark, IconCheck, IconDeviceFloppy, IconPencil, IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { ApiError } from '../api/client'
import { useSavedFilterMutation, useSavedFilters } from '../api/hooks'
import type { SavedFilter } from '../api/types'
import { SubmitButton } from './SubmitButton'
import { QueryStatus } from './QueryStatus'

/** The same feed state whatever the order of the parameters. */
function normalized(query: string): string {
  const params = [...new URLSearchParams(query)]
  params.sort(([a, x], [b, y]) => (a === b ? x.localeCompare(y) : a.localeCompare(b)))
  return new URLSearchParams(params).toString()
}

type Dialog = { mode: 'create' } | { mode: 'rename'; item: SavedFilter }

/** «Наборы»: saved filter sets of the feed (spec 001 §8.2, B58). */
export function SavedFilters() {
  const [params, setParams] = useSearchParams()
  const sets = useSavedFilters()
  const mutation = useSavedFilterMutation()
  const [opened, setOpened] = useState(false)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  // The set applied or saved last: «Перезаписать» once the feed has changed since.
  const [lastId, setLastId] = useState<number | null>(null)

  const current = normalized(params.toString())
  const items = sets.data ?? []
  const active = items.find((s) => normalized(s.query) === current)
  const last = items.find((s) => s.id === lastId)

  const apply = (item: SavedFilter) => {
    setParams(new URLSearchParams(item.query))
    setLastId(item.id)
    setOpened(false)
  }
  const overwrite = (item: SavedFilter) => mutation.mutate({ id: item.id, method: 'PATCH', json: { query: current } })
  const remove = (item: SavedFilter) => {
    setOpened(false)
    modals.openConfirmModal({
      title: `Удалить набор «${item.name}»?`,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => mutation.mutate({ id: item.id, method: 'DELETE' }),
    })
  }

  return (
    <>
      <Popover opened={opened} onChange={setOpened} position="bottom-end" width={320} shadow="md">
        <Popover.Target>
          <Button variant={active ? 'light' : 'default'} leftSection={<IconBookmark size={16} />} onClick={() => setOpened((o) => !o)}
            maw={220} styles={{ label: { overflow: 'hidden', textOverflow: 'ellipsis' } }}>
            {active ? active.name : 'Наборы'}
          </Button>
        </Popover.Target>
        <Popover.Dropdown p="xs">
          <Stack gap={2}>
            {sets.data === undefined && <QueryStatus query={sets} size="xs" py="xs" />}
            {sets.data?.length === 0 && <Text size="sm" c="dimmed" px={6}>Сохранённых наборов нет</Text>}
            {items.map((item) => (
              <Group key={item.id} gap={4} wrap="nowrap" className="va-saved-filter">
                <UnstyledButton flex={1} px={6} py={4} onClick={() => apply(item)} style={{ minWidth: 0 }}>
                  <Group gap={6} wrap="nowrap">
                    {item === active ? <IconCheck size={14} color="var(--mantine-primary-color-filled)" /> : <span style={{ width: 14 }} />}
                    <Text size="sm" truncate fw={item === active ? 600 : undefined}>{item.name}</Text>
                  </Group>
                </UnstyledButton>
                <Tooltip label="Переименовать">
                  <ActionIcon size="sm" variant="subtle" color="gray" aria-label={`Переименовать «${item.name}»`} onClick={() => (setOpened(false), setDialog({ mode: 'rename', item }))}>
                    <IconPencil size={14} />
                  </ActionIcon>
                </Tooltip>
                <Tooltip label="Удалить">
                  <ActionIcon size="sm" variant="subtle" color="gray" aria-label={`Удалить «${item.name}»`} onClick={() => remove(item)}><IconTrash size={14} /></ActionIcon>
                </Tooltip>
              </Group>
            ))}
            <Divider my={4} />
            {last && last !== active && current && (
              <Button variant="subtle" size="compact-sm" justify="start" leftSection={<IconDeviceFloppy size={14} />}
                onClick={() => (overwrite(last), setOpened(false))}>
                <Text size="sm" truncate>Перезаписать «{last.name}»</Text>
              </Button>
            )}
            <Tooltip label="Нет ни фильтров, ни запроса" disabled={!!current}>
              <Button variant="subtle" size="compact-sm" justify="start" leftSection={<IconPlus size={14} />} disabled={!current}
                onClick={() => (setOpened(false), setDialog({ mode: 'create' }))}>
                Сохранить как набор…
              </Button>
            </Tooltip>
          </Stack>
        </Popover.Dropdown>
      </Popover>
      <Modal opened={!!dialog} onClose={() => setDialog(null)} title={dialog?.mode === 'rename' ? `Переименовать «${dialog.item.name}»` : 'Сохранить набор фильтров'}>
        {dialog && (
          <NameForm initial={dialog.mode === 'rename' ? dialog.item.name : ''} onCancel={() => setDialog(null)}
            onSubmit={async (name) => {
              const saved = await mutation.mutateAsync(
                dialog.mode === 'rename'
                  ? { id: dialog.item.id, method: 'PATCH', json: { name } }
                  : { method: 'POST', json: { name, query: current } },
              )
              if (dialog.mode === 'create' && saved) setLastId(saved.id)
              setDialog(null)
            }} />
        )}
      </Modal>
    </>
  )
}

function NameForm({ initial, onSubmit, onCancel }: { initial: string; onSubmit: (name: string) => Promise<void>; onCancel: () => void }) {
  const [name, setName] = useState(initial)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    if (!name.trim()) return setError('Введите имя')
    setBusy(true)
    try {
      await onSubmit(name.trim())
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={(e) => (e.preventDefault(), void submit())}>
      <Stack>
        <TextInput label="Имя" data-autofocus value={name} error={error} onChange={(e) => (setName(e.currentTarget.value), setError(null))} />
        <Group justify="flex-end">
          <Button variant="default" onClick={onCancel}>Отмена</Button>
          <SubmitButton onClick={() => void submit()} loading={busy}>Сохранить</SubmitButton>
        </Group>
      </Stack>
    </form>
  )
}
