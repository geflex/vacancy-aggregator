import {
  ActionIcon,
  Alert,
  Button,
  Card,
  Group,
  Modal,
  MultiSelect,
  NumberInput,
  Select,
  Stack,
  Switch,
  Table,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconEdit, IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useState } from 'react'

import { useChatConfig, useSaveChatConfig } from '../../api/chat'
import { ApiError } from '../../api/client'
import { useLlmConfig } from '../../api/llm'
import type { ChatCommand, ChatConfig, ChatConfigWrite, ChatPrompt, CommandKind, ContextBlock, LetterLang } from '../../api/types'
import { useDiscardGuard } from '../../lib/unsaved'
import { QueryStatus } from '../QueryStatus'

const KINDS: { value: CommandKind; label: string }[] = [
  { value: 'prompt', label: 'Промпт' },
  { value: 'cover_letter', label: 'Письмо' },
  { value: 'tailor', label: 'Адаптация резюме' },
  { value: 'interview', label: 'Подготовка к собеседованию' },
]
const KIND_LABEL = Object.fromEntries(KINDS.map((k) => [k.value, k.label])) as Record<CommandKind, string>
const BLOCKS: { value: ContextBlock; label: string }[] = [
  { value: 'vacancy', label: 'Вакансия' },
  { value: 'resume', label: 'Резюме' },
  { value: 'draft', label: 'Черновик письма' },
]
const LANGS: { value: LetterLang; label: string }[] = [
  { value: 'auto', label: 'как резюме' },
  { value: 'ru', label: 'RU' },
  { value: 'en', label: 'EN' },
]

/** Settings → Chat (spec 045 §4.6): the commands, the prompt library and the context limits. */
export function ChatTab({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const config = useChatConfig()
  const llm = useLlmConfig()
  const save = useSaveChatConfig()
  const [doc, setDoc] = useState<ChatConfigWrite | null>(null)
  const [command, setCommand] = useState<ChatCommand | null>(null)
  const [commandNew, setCommandNew] = useState(false)
  const [prompt, setPrompt] = useState<ChatPrompt | null>(null)
  const [promptNew, setPromptNew] = useState(false)
  const saved = config.data ? toDoc(config.data) : null
  const dirty = !!doc && !!saved && JSON.stringify(doc) !== JSON.stringify(saved)

  useEffect(() => {
    if (!config.data) return
    setDoc(toDoc(config.data))
  }, [config.data])
  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])

  if (config.data === undefined) return <QueryStatus query={config} />
  if (llm.data === undefined) return <QueryStatus query={llm} />
  if (!doc) return null
  const data = config.data
  const model = llm.data

  const update = (patch: Partial<ChatConfigWrite>) => setDoc((current) => (current ? { ...current, ...patch } : current))
  const presetOptions = (kind: CommandKind) => {
    if (kind === 'tailor') return model.tailor_presets.map((p) => ({ value: p.id, label: p.name || p.id }))
    if (kind === 'interview') return model.interview_presets.map((p) => ({ value: p.id, label: p.name || p.id }))
    return model.presets.map((p) => ({ value: p.id, label: p.name || p.id }))
  }
  const saveCommand = (item: ChatCommand) => {
    const exists = doc.commands.some((c) => c.id === item.id)
    update({ commands: exists ? doc.commands.map((c) => (c.id === item.id ? item : c)) : [...doc.commands, item] })
    setCommand(null)
  }
  const removeCommand = (id: string) =>
    modals.openConfirmModal({
      title: 'Удалить команду?',
      children: <Text size="sm">Команда /{id} исчезнет из подсказки. Старые сообщения не пострадают.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => update({ commands: doc.commands.filter((c) => c.id !== id) }),
    })
  const savePrompt = (item: ChatPrompt) => {
    const exists = doc.prompts.some((p) => p.id === item.id)
    update({ prompts: exists ? doc.prompts.map((p) => (p.id === item.id ? item : p)) : [...doc.prompts, item] })
    setPrompt(null)
  }
  const removePrompt = (id: string) => {
    const used = doc.commands.filter((c) => c.prompt === id).map((c) => `/${c.id}`)
    if (used.length) {
      notifications.show({ color: 'orange', message: `Промпт используется командами: ${used.join(', ')}` })
      return
    }
    modals.openConfirmModal({
      title: 'Удалить промпт?',
      children: <Text size="sm">Промпт «{id}» удалится из библиотеки.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => update({ prompts: doc.prompts.filter((p) => p.id !== id) }),
    })
  }
  const onSave = () =>
    save.mutate(doc, {
      onSuccess: (data) => {
        setDoc(toDoc(data))
        notifications.show({ message: 'chat.yaml сохранён' })
      },
    })
  const onCancel = () => setDoc(toDoc(data))

  return (
    <Stack>
      <Group justify="space-between">
        <Text size="sm" c="dimmed">Команды и промпты чата; применяются без перезапуска. Файл: config/chat.yaml</Text>
        <Group gap="xs">
          {dirty && <Text size="xs" c="orange">есть изменения</Text>}
          <Button size="xs" variant="subtle" disabled={!dirty} onClick={onCancel}>Отмена</Button>
          <Button size="xs" disabled={!dirty} loading={save.isPending} onClick={onSave}>Сохранить</Button>
        </Group>
      </Group>
      {data.errors.length > 0 && (
        <Alert color="red" title="В chat.yaml ошибки — работает последняя валидная версия">
          {data.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      {save.error instanceof ApiError && (
        <Alert color="red" title="chat.yaml не сохранён">
          <Text size="sm">{save.error.message}</Text>
          {save.error.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}

      <Card withBorder>
        <Group justify="space-between" mb="xs">
          <Title order={5}>Команды</Title>
          <Button size="xs" variant="light" leftSection={<IconPlus size={14} />}
            onClick={() => (setCommandNew(true), setCommand(emptyCommand(doc.commands)))}>Добавить</Button>
        </Group>
        <Table.ScrollContainer minWidth={760}>
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Название</Table.Th>
                <Table.Th>id</Table.Th>
                <Table.Th>Вид</Table.Th>
                <Table.Th>Промпт / пресет</Table.Th>
                <Table.Th>Контекст</Table.Th>
                <Table.Th>Вкл.</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {doc.commands.map((c) => (
                <Table.Tr key={c.id}>
                  <Table.Td><Text size="sm">{c.name || '—'}</Text></Table.Td>
                  <Table.Td><Text size="sm">/{c.id}</Text></Table.Td>
                  <Table.Td><Text size="sm">{KIND_LABEL[c.kind]}</Text></Table.Td>
                  <Table.Td>
                    <Text size="sm">
                      {c.kind === 'prompt' ? (c.prompt ?? '—') : (c.preset ?? `по умолчанию${c.kind === 'cover_letter' ? `, ${c.lang}` : ''}`)}
                    </Text>
                  </Table.Td>
                  <Table.Td><Text size="sm">{c.context.map((b) => BLOCKS.find((x) => x.value === b)?.label).join(', ') || '—'}</Text></Table.Td>
                  <Table.Td>
                    <Switch size="xs" checked={c.enabled}
                      onChange={(e) => update({ commands: doc.commands.map((x) => (x.id === c.id ? { ...x, enabled: e.currentTarget.checked } : x)) })} />
                  </Table.Td>
                  <Table.Td>
                    <Group gap={2} justify="flex-end">
                      <ActionIcon size="sm" variant="subtle" onClick={() => (setCommandNew(false), setCommand(c))} aria-label="Изменить"><IconEdit size={14} /></ActionIcon>
                      <ActionIcon size="sm" variant="subtle" color="red" onClick={() => removeCommand(c.id)} aria-label="Удалить"><IconTrash size={14} /></ActionIcon>
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
              {doc.commands.length === 0 && (
                <Table.Tr><Table.Td colSpan={7}><Text size="sm" c="dimmed" ta="center" py="md">Команд нет — свободные запросы работают</Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>

      <Card withBorder>
        <Group justify="space-between" mb="xs">
          <Title order={5}>Библиотека промптов</Title>
          <Button size="xs" variant="light" leftSection={<IconPlus size={14} />}
            onClick={() => (setPromptNew(true), setPrompt({ id: '', name: '', text: '' }))}>Добавить</Button>
        </Group>
        <Table.ScrollContainer minWidth={560}>
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr><Table.Th>Название</Table.Th><Table.Th>id</Table.Th><Table.Th>Где используется</Table.Th><Table.Th /></Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {doc.prompts.map((p) => {
                const used = doc.commands.filter((c) => c.prompt === p.id).map((c) => `/${c.id}`)
                return (
                  <Table.Tr key={p.id}>
                    <Table.Td><Text size="sm">{p.name || '—'}</Text></Table.Td>
                    <Table.Td><Text size="sm">{p.id}</Text></Table.Td>
                    <Table.Td><Text size="sm">{used.join(', ') || '—'}</Text></Table.Td>
                    <Table.Td>
                      <Group gap={2} justify="flex-end">
                        <Tooltip label={used.length ? `Используется: ${used.join(', ')}` : 'Изменить'}>
                          <ActionIcon size="sm" variant="subtle" onClick={() => (setPromptNew(false), setPrompt(p))}><IconEdit size={14} /></ActionIcon>
                        </Tooltip>
                        <ActionIcon size="sm" variant="subtle" color="red" onClick={() => removePrompt(p.id)} aria-label="Удалить"><IconTrash size={14} /></ActionIcon>
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                )
              })}
              {doc.prompts.length === 0 && (
                <Table.Tr><Table.Td colSpan={4}><Text size="sm" c="dimmed" ta="center" py="md">Промптов нет</Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>

      <Card withBorder>
        <Title order={5} mb="sm">Ограничения контекста, символов</Title>
        <Group grow align="flex-start">
          {([
            ['history_chars', 'История после /clear'],
            ['vacancy_chars', 'Описание вакансии'],
            ['resume_chars', 'Резюме'],
            ['draft_chars', 'Черновик письма'],
          ] as const).map(([key, label]) => (
            <NumberInput key={key} size="xs" label={label} min={1000} step={1000}
              value={doc.limits[key]} onChange={(v) => update({ limits: { ...doc.limits, [key]: typeof v === 'number' ? v : doc.limits[key] } })} />
          ))}
        </Group>
      </Card>

      <Card withBorder>
        <Title order={5} mb="sm">Пресет по умолчанию</Title>
        <Select size="xs" w={300} clearable placeholder="из настроек LLM" value={doc.default_preset}
          data={model.presets.map((p) => ({ value: p.id, label: p.name || p.id }))}
          onChange={(v) => update({ default_preset: v })} />
      </Card>

      {command && (
        <CommandModal item={command} isNew={commandNew} prompts={doc.prompts} presetOptions={presetOptions}
          onClose={() => setCommand(null)} onSave={saveCommand} />
      )}
      {prompt && <PromptModal item={prompt} isNew={promptNew} onClose={() => setPrompt(null)} onSave={savePrompt} />}
    </Stack>
  )
}

function toDoc(config: ChatConfig): ChatConfigWrite {
  return {
    default_preset: config.default_preset,
    prompts: config.prompts.map((p) => ({ ...p })),
    commands: config.commands.map(({ unavailable: _unavailable, ...c }) => ({ ...c })),
    limits: { ...config.limits },
    version: config.version,
  }
}

function emptyCommand(existing: ChatCommand[]): ChatCommand {
  let n = existing.length + 1
  while (existing.some((c) => c.id === `command-${n}`)) n += 1
  return {
    id: `command-${n}`,
    name: '',
    description: '',
    kind: 'prompt',
    prompt: null,
    context: ['vacancy'],
    history: true,
    preset: null,
    lang: 'auto',
    enabled: true,
  }
}

function CommandModal({ item, isNew, prompts, presetOptions, onClose, onSave }: {
  item: ChatCommand
  isNew: boolean
  prompts: ChatPrompt[]
  presetOptions: (kind: CommandKind) => { value: string; label: string }[]
  onClose: () => void
  onSave: (item: ChatCommand) => void
}) {
  const [draft, setDraft] = useState(item)
  const set = (patch: Partial<ChatCommand>) => setDraft({ ...draft, ...patch })
  const valid = draft.id.trim() && draft.name.trim() &&
    (draft.kind !== 'prompt' || !!draft.prompt) && /^[a-z0-9][a-z0-9_.-]*$/.test(draft.id)
  const close = useDiscardGuard(JSON.stringify(draft) !== JSON.stringify(item), onClose, {
    text: 'Изменения команды не сохранены.',
  })
  return (
    <Modal opened onClose={close} title={isNew ? 'Новая команда' : `Команда /${item.id}`} size="lg">
      <Stack gap="sm">
        <Group grow align="flex-start">
          <TextInput size="xs" label="id" description="латиница, цифры, «-», «_», «.»; не меняется"
            value={draft.id} disabled={!isNew} onChange={(e) => set({ id: e.currentTarget.value })} />
          <TextInput size="xs" label="Название" value={draft.name} onChange={(e) => set({ name: e.currentTarget.value })} />
        </Group>
        <TextInput size="xs" label="Описание" value={draft.description} onChange={(e) => set({ description: e.currentTarget.value })} />
        <Group grow align="flex-start">
          <Select size="xs" label="Вид" allowDeselect={false} data={KINDS} value={draft.kind} onChange={(v) => v && set({ kind: v as CommandKind, prompt: v === 'prompt' ? draft.prompt : null })} />
          <Select size="xs" label="Пресет" clearable placeholder="по умолчанию" data={presetOptions(draft.kind)}
            value={draft.preset} onChange={(v) => set({ preset: v })} />
        </Group>
        {draft.kind === 'prompt' && (
          <>
            <Select size="xs" label="Промпт" allowDeselect={false} data={prompts.map((p) => ({ value: p.id, label: p.name || p.id }))}
              value={draft.prompt} onChange={(v) => set({ prompt: v })} />
            <MultiSelect size="xs" label="Блоки контекста" data={BLOCKS} value={draft.context}
              onChange={(v) => set({ context: v as ContextBlock[] })} />
            <Switch size="xs" label="Передавать историю чата" checked={draft.history}
              onChange={(e) => set({ history: e.currentTarget.checked })} />
          </>
        )}
        {draft.kind === 'cover_letter' && (
          <Select size="xs" label="Язык письма" allowDeselect={false} data={LANGS} value={draft.lang}
            onChange={(v) => v && set({ lang: v as LetterLang })} />
        )}
        <Group justify="flex-end">
          <Button size="xs" variant="subtle" onClick={close}>Отмена</Button>
          <Button size="xs" disabled={!valid} onClick={() => onSave({ ...draft, id: draft.id.trim() })}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}

function PromptModal({ item, isNew, onClose, onSave }: {
  item: ChatPrompt
  isNew: boolean
  onClose: () => void
  onSave: (item: ChatPrompt) => void
}) {
  const [draft, setDraft] = useState(item)
  const valid = /^[a-z0-9][a-z0-9_.-]*$/.test(draft.id) && draft.text.trim()
  const close = useDiscardGuard(JSON.stringify(draft) !== JSON.stringify(item), onClose, {
    text: 'Текст промпта не сохранён.',
  })
  return (
    <Modal opened onClose={close} title="Промпт" size="lg">
      <Stack gap="sm">
        <Group grow align="flex-start">
          <TextInput size="xs" label="id" value={draft.id} disabled={!isNew} onChange={(e) => setDraft({ ...draft, id: e.currentTarget.value })} />
          <TextInput size="xs" label="Название" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.currentTarget.value })} />
        </Group>
        <Textarea size="xs" label="Текст" autosize minRows={10} maxRows={30} styles={{ input: { fontFamily: 'monospace' } }}
          value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.currentTarget.value })} />
        <Group justify="flex-end">
          <Button size="xs" variant="subtle" onClick={close}>Отмена</Button>
          <Button size="xs" disabled={!valid} onClick={() => onSave(draft)}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}
