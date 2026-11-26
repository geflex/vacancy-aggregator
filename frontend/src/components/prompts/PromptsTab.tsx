import { ActionIcon, Alert, Button, Card, Group, Modal, Stack, Table, TagsInput, Text, Textarea, TextInput, Title, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconCopy, IconEdit, IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useState } from 'react'

import { ApiError } from '../../api/client'
import { usePrompts, useSavePrompts } from '../../api/prompts'
import type { Prompt, PromptOut } from '../../api/types'
import { useDiscardGuard } from '../../lib/unsaved'
import { QueryStatus } from '../QueryStatus'

const ID = /^[a-z0-9][a-z0-9_.-]*$/

/** Settings → «Промпты» (spec 050 §7.1): built-ins for reading and copying, own prompts. */
export function PromptsTab({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const config = usePrompts()
  const save = useSavePrompts()
  const [edit, setEdit] = useState<{ item: Prompt; isNew: boolean } | null>(null)
  useEffect(() => {
    onDirtyChange?.(!!edit)
  }, [edit, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])

  if (config.data === undefined) return <QueryStatus query={config} />
  const data = config.data
  const own = data.prompts.filter((p) => !p.builtin)
  const write = (prompts: Prompt[], message: string, onDone?: () => void) =>
    save.mutate(
      { prompts, version: data.version },
      {
        onSuccess: () => {
          notifications.show({ message })
          onDone?.()
        },
      },
    )
  const remove = (p: PromptOut) =>
    modals.openConfirmModal({
      title: `Удалить промпт «${p.name || p.id}»?`,
      children: <Text size="sm">Промпт удалится из config/prompts.yaml. История запросов не изменится.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => write(own.filter((x) => x.id !== p.id).map(toPrompt), 'Промпт удалён'),
    })

  return (
    <Stack>
      <Group justify="space-between">
        <Text size="sm" c="dimmed">
          Промпты отдельно от моделей: один промпт можно выбрать у нескольких пресетов. Файл: config/prompts.yaml
        </Text>
        <Button size="xs" variant="light" leftSection={<IconPlus size={14} />}
          onClick={() => setEdit({ item: empty(), isNew: true })}>Добавить</Button>
      </Group>

      {data.errors.length > 0 && (
        <Alert color="red" title="В prompts.yaml ошибки — работает последняя валидная версия">
          {data.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      {save.error instanceof ApiError && (
        <Alert color="red" title="prompts.yaml не сохранён">
          <Text size="sm">{save.error.message}</Text>
          {save.error.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}

      <Card withBorder>
        <Title order={5} mb="xs">Промпты</Title>
        <Table.ScrollContainer minWidth={780}>
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Название</Table.Th>
                <Table.Th>Тип</Table.Th>
                <Table.Th>Где используется</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {data.prompts.map((p) => (
                <Table.Tr key={p.id}>
                  <Table.Td>
                    <Text size="sm">{p.name || p.id}</Text>
                    <Text size="xs" c="dimmed">{p.id}</Text>
                  </Table.Td>
                  <Table.Td><Text size="sm">{p.builtin ? 'встроенный' : 'свой'}</Text></Table.Td>
                  <Table.Td><Text size="xs" c="dimmed">{p.used_in.join('; ') || '—'}</Text></Table.Td>
                  <Table.Td>
                    <Group gap={2} justify="flex-end" wrap="nowrap">
                      {p.builtin ? (
                        <Tooltip label="Скопировать в свой промпт">
                          <ActionIcon size="sm" variant="subtle" aria-label="Скопировать"
                            onClick={() => setEdit({
                              item: { id: '', name: `${p.name || p.id} (копия)`, text: p.text, requires: [...p.requires] },
                              isNew: true,
                            })}><IconCopy size={14} /></ActionIcon>
                        </Tooltip>
                      ) : (
                        <>
                          <ActionIcon size="sm" variant="subtle" aria-label="Изменить"
                            onClick={() => setEdit({ item: toPrompt(p), isNew: false })}><IconEdit size={14} /></ActionIcon>
                          <Tooltip label={p.used_in.length ? `Используется: ${p.used_in.join('; ')}` : 'Удалить'} disabled={!p.used_in.length}>
                            <ActionIcon size="sm" variant="subtle" color="red" aria-label="Удалить"
                              disabled={p.used_in.length > 0} onClick={() => remove(p)}><IconTrash size={14} /></ActionIcon>
                          </Tooltip>
                        </>
                      )}
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>

      {edit && (
        <PromptModal item={edit.item} isNew={edit.isNew} version={data.version} saving={save.isPending}
          onClose={() => setEdit(null)}
          onSave={(item) => {
            const exists = own.some((p) => p.id === item.id)
            write(exists ? own.map((p) => (p.id === item.id ? item : p)) : [...own, item], 'Промпт сохранён', () => setEdit(null))
          }} />
      )}
    </Stack>
  )
}

function empty(): Prompt {
  return { id: '', name: '', text: '', requires: [] }
}

function toPrompt(p: PromptOut): Prompt {
  return { id: p.id, name: p.name, text: p.text, requires: [...p.requires] }
}

function PromptModal({ item, isNew, version, saving, onClose, onSave }: {
  item: Prompt
  isNew: boolean
  version: string
  saving: boolean
  onClose: () => void
  onSave: (item: Prompt) => void
}) {
  const [draft, setDraft] = useState(item)
  const set = (patch: Partial<Prompt>) => setDraft({ ...draft, ...patch })
  const idOk = ID.test(draft.id) && !draft.id.startsWith('builtin.')
  const valid = idOk && draft.text.trim()
  const close = useDiscardGuard(JSON.stringify(draft) !== JSON.stringify(item), onClose, {
    text: 'Изменения промпта не сохранены.',
  })
  return (
    <Modal opened onClose={close} title={isNew ? 'Новый промпт' : `Промпт ${item.id}`} size="xl">
      <Stack gap="sm">
        <Group grow align="flex-start">
          <TextInput size="xs" label="id" required disabled={!isNew} value={draft.id}
            description="латиница, цифры, «-», «_», «.»; не меняется"
            error={draft.id && !idOk ? 'латиница, цифры, «-», «_», «.»; без builtin.' : undefined}
            onChange={(e) => set({ id: e.currentTarget.value })} />
          <TextInput size="xs" label="Название" value={draft.name} onChange={(e) => set({ name: e.currentTarget.value })} />
        </Group>
        <Textarea size="xs" label="Текст" autosize minRows={10} maxRows={30} required
          description="Системная инструкция; блоки вакансии, резюме и черновика добавляет код"
          styles={{ input: { fontFamily: 'monospace' } }}
          value={draft.text} onChange={(e) => set({ text: e.currentTarget.value })} />
        <TagsInput size="xs" label="Обязательные упоминания" value={draft.requires}
          description="Проверяется наличие в тексте, без подстановки: {vacancy}, TailorReply, «черновик»…"
          onChange={(requires) => set({ requires })} />
        <Text size="xs" c="dimmed">Версия config/prompts.yaml: {version}</Text>
        <Group justify="flex-end">
          <Button size="xs" variant="subtle" onClick={close}>Отмена</Button>
          <Button size="xs" loading={saving} disabled={!valid} onClick={() => onSave({ ...draft, id: draft.id.trim() })}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}
