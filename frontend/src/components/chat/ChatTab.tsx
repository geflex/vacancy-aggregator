import {
  ActionIcon,
  Alert,
  Anchor,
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
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconEdit, IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'

import { useChatConfig, useSaveChatConfig } from '../../api/chat'
import { ApiError } from '../../api/client'
import { useLlmConfig } from '../../api/llm'
import { usePrompts } from '../../api/prompts'
import type { ChatCommand, ChatConfig, ChatConfigWrite, CommandKind, ContextBlock, FeedReviewSettings, LetterLang, PromptOut } from '../../api/types'
import { PLATFORM_LABELS } from '../../lib/format'
import { useDiscardGuard } from '../../lib/unsaved'
import { QueryStatus } from '../QueryStatus'

const KINDS: { value: CommandKind; label: string }[] = [
  { value: 'prompt', label: 'Промпт' },
  { value: 'cover_letter', label: 'Сопроводительное' },
  { value: 'tailor', label: 'Адаптация резюме' },
  { value: 'interview', label: 'Подготовка к собеседованию' },
  { value: 'feed_review', label: 'Разбор ленты' },
]
const KIND_LABEL = Object.fromEntries(KINDS.map((k) => [k.value, k.label])) as Record<CommandKind, string>
const REVIEW_DEFAULT: FeedReviewSettings = {
  max_items: 50,
  skip_reviewed: true,
  no_tailor_platforms: ['hh'],
  confirm: { hide: true, priority: true, notes: true, delete: true, metadata: true },
}
const REVIEW_PLATFORMS = Object.entries(PLATFORM_LABELS)
  .filter(([id]) => id !== 'telegraph' && id !== 'manual')
  .map(([value, label]) => ({ value, label }))
const BLOCKS: { value: ContextBlock; label: string }[] = [
  { value: 'vacancy', label: 'Вакансия' },
  { value: 'resume', label: 'Резюме' },
  { value: 'draft', label: 'Черновик сопроводительного' },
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
  const prompts = usePrompts()
  const save = useSaveChatConfig()
  const [doc, setDoc] = useState<ChatConfigWrite | null>(null)
  const [command, setCommand] = useState<ChatCommand | null>(null)
  const [commandNew, setCommandNew] = useState(false)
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
  if (prompts.data === undefined) return <QueryStatus query={prompts} />
  if (!doc) return null
  const data = config.data
  const model = llm.data
  const promptOptions = prompts.data.prompts

  const update = (patch: Partial<ChatConfigWrite>) => setDoc((current) => (current ? { ...current, ...patch } : current))
  const presetOptions = (kind: CommandKind) => {
    if (kind === 'tailor') return model.tailor_presets.map((p) => ({ value: p.id, label: p.name || p.id }))
    if (kind === 'interview') return model.interview_presets.map((p) => ({ value: p.id, label: p.name || p.id }))
    return model.presets.map((p) => ({ value: p.id, label: p.name || p.id }))
  }
  const providerOptions = model.providers.map((p) => ({ value: p.id, label: p.name || p.id }))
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
        <Text size="sm" c="dimmed">
          Команды чата; применяются без перезапуска. Файл: config/chat.yaml. Промпты —{' '}
          <Anchor component={Link} to="/settings/prompts" size="sm">в библиотеке</Anchor>.
        </Text>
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
                      {c.kind === 'prompt'
                        ? (c.prompt ?? '—')
                        : c.kind === 'feed_review'
                          ? `${c.provider ?? '—'} · ${c.model ?? '—'}`
                          : (c.preset ?? `по умолчанию${c.kind === 'cover_letter' ? `, ${c.lang}` : ''}`)}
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
        <Title order={5} mb="sm">Ограничения контекста, символов</Title>
        <Group grow align="flex-start">
          {([
            ['history_chars', 'История после /clear'],
            ['vacancy_chars', 'Описание вакансии'],
            ['resume_chars', 'Резюме'],
            ['draft_chars', 'Черновик сопроводительного'],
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
        <CommandModal item={command} isNew={commandNew} prompts={promptOptions} presetOptions={presetOptions}
          providerOptions={providerOptions}
          onClose={() => setCommand(null)} onSave={saveCommand} />
      )}
    </Stack>
  )
}

function toDoc(config: ChatConfig): ChatConfigWrite {
  return {
    default_preset: config.default_preset,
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
    provider: null,
    model: null,
    params: {},
    prompts: {},
    review: null,
    enabled: true,
  }
}

function CommandModal({ item, isNew, prompts, presetOptions, providerOptions, onClose, onSave }: {
  item: ChatCommand
  isNew: boolean
  prompts: PromptOut[]
  presetOptions: (kind: CommandKind) => { value: string; label: string }[]
  providerOptions: { value: string; label: string }[]
  onClose: () => void
  onSave: (item: ChatCommand) => void
}) {
  const [draft, setDraft] = useState(item)
  const set = (patch: Partial<ChatCommand>) => setDraft({ ...draft, ...patch })
  const review = draft.review ?? REVIEW_DEFAULT
  const setReview = (patch: Partial<FeedReviewSettings>) =>
    set({ review: { ...review, ...patch } })
  const valid = draft.id.trim() && draft.name.trim() &&
    (draft.kind !== 'prompt' || !!draft.prompt) &&
    (draft.kind !== 'feed_review' || (!!draft.provider && !!draft.model &&
      !!draft.prompts.triage && !!draft.prompts.decide)) &&
    /^[a-z0-9][a-z0-9_.-]*$/.test(draft.id)
  const promptOptions = prompts.map((p) => ({ value: p.id, label: `${p.name || p.id}${p.builtin ? ' · встроенный' : ''}` }))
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
          <Select size="xs" label="Вид" allowDeselect={false} data={KINDS} value={draft.kind}
            onChange={(v) => {
              if (!v) return
              const kind = v as CommandKind
              set({
                kind,
                prompt: kind === 'prompt' ? draft.prompt : null,
                ...(kind === 'feed_review'
                  ? {}
                  : { provider: null, model: null, params: {}, prompts: {}, review: null }),
              })
            }} />
          {draft.kind !== 'feed_review' && (
            <Select size="xs" label="Пресет" clearable placeholder="по умолчанию" data={presetOptions(draft.kind)}
              value={draft.preset} onChange={(v) => set({ preset: v })} />
          )}
        </Group>
        {draft.kind === 'prompt' && (
          <>
            <Select size="xs" label="Промпт" allowDeselect={false}
              data={prompts.map((p) => ({ value: p.id, label: `${p.name || p.id}${p.builtin ? ' · встроенный' : ''}` }))}
              value={draft.prompt} onChange={(v) => set({ prompt: v })} />
            <MultiSelect size="xs" label="Блоки контекста" data={BLOCKS} value={draft.context}
              onChange={(v) => set({ context: v as ContextBlock[] })} />
            <Switch size="xs" label="Передавать историю чата" checked={draft.history}
              onChange={(e) => set({ history: e.currentTarget.checked })} />
          </>
        )}
        {draft.kind === 'cover_letter' && (
          <Select size="xs" label="Язык сопроводительного" allowDeselect={false} data={LANGS} value={draft.lang}
            onChange={(v) => v && set({ lang: v as LetterLang })} />
        )}
        {draft.kind === 'feed_review' && (
          <>
            <Group grow align="flex-start">
              <Select size="xs" label="Провайдер" allowDeselect={false} data={providerOptions}
                value={draft.provider} onChange={(v) => set({ provider: v })} />
              <TextInput size="xs" label="Модель" value={draft.model ?? ''}
                onChange={(e) => set({ model: e.currentTarget.value })} />
            </Group>
            <Group grow align="flex-start">
              <Select size="xs" label="Промпт триажа" allowDeselect={false} data={promptOptions}
                value={draft.prompts.triage ?? null}
                onChange={(v) => v && set({ prompts: { ...draft.prompts, triage: v } })} />
              <Select size="xs" label="Промпт решения" allowDeselect={false} data={promptOptions}
                value={draft.prompts.decide ?? null}
                onChange={(v) => v && set({ prompts: { ...draft.prompts, decide: v } })} />
            </Group>
            <Textarea size="xs" label="Параметры (JSON)" autosize minRows={2}
              defaultValue={JSON.stringify(draft.params, null, 2)}
              onBlur={(e) => {
                try {
                  const parsed = JSON.parse(e.currentTarget.value || '{}')
                  if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) set({ params: parsed })
                } catch {
                  notifications.show({ color: 'red', message: 'Параметры: ожидается JSON-объект' })
                }
              }} />
            <Group grow align="flex-start">
              <NumberInput size="xs" label="Вакансий за прогон" min={1} max={500}
                value={review.max_items}
                onChange={(v) => typeof v === 'number' && setReview({ max_items: v })} />
              <MultiSelect size="xs" label="Платформы без адаптации" data={REVIEW_PLATFORMS}
                value={review.no_tailor_platforms}
                onChange={(v) => setReview({ no_tailor_platforms: v })} />
            </Group>
            <Switch size="xs" label="Пропускать уже разобранные"
              description="Без изменений у работодателя и состава группы"
              checked={review.skip_reviewed}
              onChange={(e) => setReview({ skip_reviewed: e.currentTarget.checked })} />
            <Text size="xs" fw={500}>Подтверждение действий</Text>
            <Group>
              {([
                ['hide', 'Скрытие'],
                ['priority', 'Приоритет'],
                ['notes', 'Заметки'],
                ['delete', 'Удаление'],
                ['metadata', 'Метаданные'],
              ] as const).map(([kind, label]) => (
                <Switch key={kind} size="xs" label={label}
                  checked={review.confirm[kind]}
                  onChange={(e) =>
                    setReview({
                      confirm: { ...review.confirm, [kind]: e.currentTarget.checked },
                    })
                  } />
              ))}
            </Group>
            {!review.confirm.delete && (
              <Alert color="red">
                Удаление без подтверждения: мусор будет удаляться сразу после решения, отменить
                удаление нельзя.
              </Alert>
            )}
          </>
        )}
        <Group justify="flex-end">
          <Button size="xs" variant="subtle" onClick={close}>Отмена</Button>
          <Button size="xs" disabled={!valid} onClick={() => onSave({ ...draft, id: draft.id.trim() })}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}
