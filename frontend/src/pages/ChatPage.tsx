import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Box,
  Button,
  Card,
  Group,
  Modal,
  Select,
  SimpleGrid,
  Stack,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
  UnstyledButton,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import {
  chatKeys,
  regenerateMessage,
  sendMessage,
  useActivateVersion,
  useChat,
  useChatConfig,
  useChats,
  useCreateChat,
  useDeleteChat,
  useDeleteDraft,
  useDraft,
  usePatchChat,
  useSaveMessageDraft,
} from '../api/chat'
import { ApiError } from '../api/client'
import { useCvVariants, useVacancy } from '../api/hooks'
import { useLlmConfig } from '../api/llm'
import type { ChatCommandOut, ChatEvent, ChatMessage } from '../api/types'
import { useQueryClient } from '@tanstack/react-query'
import { ChatMessageView, StreamingAnswer } from '../components/chat/ChatMessageView'
import { Composer } from '../components/chat/Composer'
import { PageHeader } from '../components/PageHeader'
import { QueryStatus } from '../components/QueryStatus'
import { StartSessionModal } from '../components/interview/StartSessionModal'
import { formatDate, fromNow } from '../lib/format'

const BUILTIN: ChatCommandOut[] = [
  { id: 'clear', name: 'Очистить контекст', description: 'История остаётся видимой, но следующие запросы идут без неё', kind: 'prompt', prompt: null, context: [], history: false, preset: null, lang: 'auto', enabled: true, unavailable: null },
  { id: 'help', name: 'Команды', description: 'Список доступных команд', kind: 'prompt', prompt: null, context: [], history: false, preset: null, lang: 'auto', enabled: true, unavailable: null },
]

interface Streaming {
  user: string | null
  command: string | null
  text: string
  error: string | null
}

export function ChatPage() {
  const { id, chatId } = useParams()
  const vacancyId = Number(id)
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const wantsNew = params.get('new') === '1'
  const queries = useQueryClient()
  const config = useChatConfig()
  const llm = useLlmConfig()
  const chats = useChats(vacancyId)
  const vacancy = useVacancy(vacancyId)
  const variants = useCvVariants()
  const activeId = chatId ? Number(chatId) : wantsNew ? null : (chats.data?.[0]?.id ?? null)
  const chat = useChat(activeId)
  const create = useCreateChat(vacancyId)
  const patch = usePatchChat(vacancyId)
  const remove = useDeleteChat(vacancyId)
  const activate = useActivateVersion(vacancyId)
  const saveDraft = useSaveMessageDraft(activeId ?? 0)
  const deleteDraft = useDeleteDraft(vacancyId)
  const draft = useDraft(vacancyId, activeId !== null)

  const [newVariant, setNewVariant] = useState<number | null>(null)
  const [newPreset, setNewPreset] = useState<string | null>(null)
  const [stream, setStream] = useState<Streaming | null>(null)
  const [editing, setEditing] = useState<ChatMessage | null>(null)
  const [editText, setEditText] = useState('')
  const [interview, setInterview] = useState<Record<string, unknown> | null>(null)
  const [title, setTitle] = useState('')
  const abort = useRef<AbortController | null>(null)
  const bottom = useRef<HTMLDivElement | null>(null)

  const detail = chat.data
  useEffect(() => {
    if (detail) setTitle(detail.title)
  }, [detail])

  // The feed scrolls to the newest message while the user has not scrolled up.
  useEffect(() => {
    if (stream) bottom.current?.scrollIntoView({ block: 'end' })
  }, [stream?.text, stream])

  if (config.data === undefined) return <QueryStatus query={config} />
  if (llm.data === undefined) return <QueryStatus query={llm} />
  if (chats.data === undefined) return <QueryStatus query={chats} />
  if (vacancy.data === undefined) return <QueryStatus query={vacancy} />
  if (activeId !== null && detail === undefined) return <QueryStatus query={chat} />

  const cfg = config.data
  const llmConfig = llm.data
  const allVariants = variants.data ?? []
  const bound = allVariants.filter((v) => v.vacancy?.id === vacancyId)
  const headerVariant = detail?.cv_variant_id ?? newVariant ?? bound[0]?.id ?? null
  const headerPreset = detail?.preset_id ?? newPreset
  const chatCommands = [...BUILTIN, ...cfg.commands.filter((c) => c.enabled)]

  const presetProvider = (id: string | null | undefined) =>
    llmConfig.presets.find((p) => p.id === id)?.provider

  const problem = (command: ChatCommandOut): string | null => {
    if (command.id === 'clear' || command.id === 'help') return null
    if (command.unavailable) return command.unavailable
    if (command.kind === 'tailor' || command.kind === 'cover_letter') {
      if (headerVariant === null) return 'нужен вариант резюме'
      const variant = allVariants.find((v) => v.id === headerVariant)
      if (command.kind === 'tailor' && variant?.vacancy?.id !== vacancyId) {
        return 'нужен вариант, привязанный к вакансии'
      }
    }
    const own = command.preset
    let provider: string | undefined
    if (command.kind === 'tailor') {
      provider = llmConfig.tailor_presets.find((p) => p.id === (own ?? llmConfig.default_tailor_preset))?.provider
    } else if (command.kind === 'interview') {
      provider = llmConfig.interview_presets.find((p) => p.id === (own ?? llmConfig.default_interview_preset))?.provider
    } else {
      provider = presetProvider(own ?? headerPreset ?? cfg.default_preset ?? llmConfig.default_preset)
    }
    if (provider && !llmConfig.keys[provider]?.set) return 'нет ключа API провайдера'
    return null
  }

  const fail = (error: unknown) => {
    if ((error as Error).name === 'AbortError') return
    const e = error as ApiError
    notifications.show({
      color: 'red',
      title: 'Не удалось отправить',
      message: [e.message, ...(e.errors ?? [])].join('\n'),
      autoClose: 10000,
    })
  }

  const streamEvents = (
    onEvent: (e: ChatEvent) => void,
  ) => (e: ChatEvent) => {
    if ('delta' in e) setStream((s) => (s ? { ...s, text: s.text + e.delta } : s))
    else if ('error' in e) setStream((s) => (s ? { ...s, error: e.error } : s))
    onEvent(e)
  }

  const finish = () => {
    abort.current = null
    queries.invalidateQueries({ queryKey: chatKeys.chat(activeId ?? 0) })
    queries.invalidateQueries({ queryKey: chatKeys.chats(vacancyId) })
    queries.invalidateQueries({ queryKey: ['draft'] })
    // A stopped stream is saved by the server a moment after the client goes away.
    window.setTimeout(() => {
      queries.invalidateQueries({ queryKey: chatKeys.chat(activeId ?? 0) })
      queries.invalidateQueries({ queryKey: chatKeys.chats(vacancyId) })
    }, 1200)
    setStream(null)
  }

  const run = async (id: number, text: string, command: string | null, parentId: number | null) => {
    const controller = new AbortController()
    abort.current = controller
    setStream({ user: text, command, text: '', error: null })
    try {
      await sendMessage(
        id,
        { content: text, command, preset_id: headerPreset, parent_id: parentId },
        streamEvents(() => undefined),
        controller.signal,
      )
    } catch (error) {
      fail(error)
    } finally {
      finish()
    }
  }

  const send = async (text: string, command: string | null): Promise<boolean> => {
    if (stream) return false
    let id = activeId
    try {
      if (id === null) {
        const created = await create.mutateAsync({
          cv_variant_id: headerVariant,
          preset_id: headerPreset,
        })
        id = created.id
        navigate(`/vacancies/${vacancyId}/chat/${id}`, { replace: true })
      }
      await run(id, text, command, null)
      return true
    } catch (error) {
      fail(error)
      return false
    }
  }

  const regenerate = async (message: ChatMessage) => {
    if (activeId === null || stream) return
    const controller = new AbortController()
    abort.current = controller
    setStream({ user: null, command: null, text: '', error: null })
    try {
      await regenerateMessage(activeId, message.id, streamEvents(() => undefined), controller.signal)
    } catch (error) {
      fail(error)
    } finally {
      finish()
    }
  }

  const edit = async () => {
    if (!editing || activeId === null || !editText.trim() || stream) return
    const source = editing
    setEditing(null)
    const controller = new AbortController()
    abort.current = controller
    setStream({ user: editText, command: source.command_id, text: '', error: null })
    try {
      await sendMessage(
        activeId,
        { content: editText, command: null, preset_id: headerPreset, parent_id: source.id },
        streamEvents(() => undefined),
        controller.signal,
      )
    } catch (error) {
      fail(error)
    } finally {
      finish()
    }
  }

  const saveAsDraft = (message: ChatMessage) => {
    const current = draft.data
    const write = () => saveDraft.mutate(message.id, {
      onSuccess: () => notifications.show({ message: 'Сохранено в черновик письма' }),
    })
    if (current && current.text.trim() && current.text.trim() !== message.content.trim()) {
      modals.openConfirmModal({
        title: 'Заменить черновик?',
        children: <Text size="sm">В черновике уже есть текст. Он будет заменён этим ответом.</Text>,
        labels: { confirm: 'Заменить', cancel: 'Отмена' },
        onConfirm: write,
      })
    } else {
      write()
    }
  }

  const openNew = () => {
    setNewVariant(null)
    setNewPreset(null)
    navigate(`/vacancies/${vacancyId}/chat?new=1`)
  }

  const confirmDelete = () =>
    modals.openConfirmModal({
      title: 'Удалить чат?',
      children: <Text size="sm">Сообщения чата удалятся. Адаптации, письма и сессии останутся в своих разделах.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(activeId!, {
        onSuccess: () => {
          notifications.show({ message: 'Чат удалён' })
          navigate(`/vacancies/${vacancyId}/chat?new=1`, { replace: true })
        },
      }),
    })

  const setVariant = (value: string | null) => {
    const variant = value ? Number(value) : null
    if (activeId !== null) patch.mutate({ id: activeId, cv_variant_id: variant })
    else setNewVariant(variant)
  }

  const setPreset = (value: string | null) => {
    if (activeId !== null) patch.mutate({ id: activeId, preset_id: value })
    else setNewPreset(value)
  }

  const saveTitle = () => {
    const next = title.trim()
    if (activeId === null || !next || next === detail?.title) return
    patch.mutate({ id: activeId, title: next })
  }

  const list = chats.data
  const messages = detail?.messages ?? []
  const actions = {
    vacancyId,
    busy: !!stream,
    onRegenerate: (m: ChatMessage) => void regenerate(m),
    onEdit: (m: ChatMessage) => (setEditing(m), setEditText(m.content)),
    onActivate: (m: ChatMessage) => activate.mutate({ chatId: activeId!, messageId: m.siblings[0] }),
    onSaveDraft: saveAsDraft,
    onStartInterview: (artifact: Record<string, unknown>) => setInterview(artifact),
  }

  return (
    <Stack gap="md">
      <PageHeader title="Чат по вакансии">
        <Anchor component={Link} to={`/vacancies/${vacancyId}`} size="sm">{vacancy.data.title}</Anchor>
      </PageHeader>
      <Group align="flex-start" gap="md" wrap="nowrap">
        <Box visibleFrom="md" w={250} style={{ flexShrink: 0 }}>
          <Card withBorder p="xs">
            <Button size="xs" variant="light" leftSection={<IconPlus size={14} />} fullWidth onClick={openNew}>
              Новый чат
            </Button>
            <Stack gap={2} mt="xs">
              {list.map((item) => (
                <UnstyledButton key={item.id} component={Link} to={`/vacancies/${vacancyId}/chat/${item.id}`}
                  p="xs" style={{ borderRadius: 8, background: item.id === activeId ? 'var(--va-col-bg)' : undefined }}>
                  <Text size="sm" fw={item.id === activeId ? 600 : 500} lineClamp={1}>{item.title}</Text>
                  <Group gap={4} justify="space-between" wrap="nowrap">
                    <Text size="xs" c="dimmed" lineClamp={1}>{item.last_message ?? 'пусто'}</Text>
                    <Text size="xs" c="dimmed" style={{ flexShrink: 0 }}>{fromNow(item.updated_at)}</Text>
                  </Group>
                </UnstyledButton>
              ))}
              {list.length === 0 && <Text size="sm" c="dimmed" p="xs">Чатов пока нет</Text>}
            </Stack>
          </Card>
        </Box>
        <Stack gap="sm" style={{ flex: 1, minWidth: 0 }}>
          <Card withBorder p="sm">
            <Group gap="xs" wrap="wrap" align="flex-end">
              {activeId !== null ? (
                <TextInput size="xs" flex={1} miw={180} label="Название" value={title}
                  onChange={(e) => setTitle(e.currentTarget.value)} onBlur={saveTitle}
                  onKeyDown={(e) => e.key === 'Enter' && (e.currentTarget.blur(), saveTitle())} />
              ) : (
                <Badge size="lg" variant="light">Новый чат</Badge>
              )}
              <Select size="xs" label="Резюме" w={230} searchable clearable value={headerVariant === null ? null : String(headerVariant)}
                onChange={setVariant} data={[
                  ...(bound.length ? [{ group: 'Под вакансию', items: bound.map((v) => ({ value: String(v.id), label: v.name })) }] : []),
                  ...(allVariants.filter((v) => v.vacancy?.id !== vacancyId).length ? [{
                    group: 'Другие',
                    items: allVariants.filter((v) => v.vacancy?.id !== vacancyId).map((v) => ({ value: String(v.id), label: v.name })),
                  }] : []),
                ]} />
              <Select size="xs" label="Пресет" w={190} clearable placeholder="по умолчанию" value={headerPreset}
                onChange={setPreset} data={llmConfig.presets.map((p) => ({ value: p.id, label: p.name || p.id }))} />
              <Group gap={4} ml="auto">
                <Button size="xs" variant="subtle" component={Link} to={`/vacancies/${vacancyId}`}>К вакансии</Button>
                {activeId !== null && (
                  <Tooltip label="Удалить чат">
                    <ActionIcon variant="subtle" color="red" onClick={confirmDelete} loading={remove.isPending}>
                      <IconTrash size={16} />
                    </ActionIcon>
                  </Tooltip>
                )}
              </Group>
            </Group>
            {activeId === null && (
              <Select mt="xs" size="xs" hiddenFrom="md" placeholder="Чат" label="Чаты"
                value={null} onChange={(v) => v && navigate(`/vacancies/${vacancyId}/chat/${v}`)}
                data={list.map((c) => ({ value: String(c.id), label: c.title }))} />
            )}
          </Card>

          {cfg.errors.length > 0 && (
            <Alert color="red" title="Ошибки chat.yaml — работает последняя валидная версия">
              {cfg.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
            </Alert>
          )}

          {draft.data && activeId !== null && (
            <Alert color="blue" variant="light" p="xs">
              <Group justify="space-between" wrap="nowrap">
                <Text size="sm" lineClamp={1}>Есть черновик письма · {formatDate(draft.data.updated_at)}</Text>
                <Group gap="xs">
                  <Anchor component={Link} to={`/vacancies/${vacancyId}?apply=1`} size="sm">Открыть отклик</Anchor>
                  <Button size="compact-xs" variant="subtle" color="gray" onClick={() => modals.openConfirmModal({
                    title: 'Очистить черновик?',
                    children: <Text size="sm">Текст черновика удалится. Письмо отправленного отклика это не затронет.</Text>,
                    labels: { confirm: 'Очистить', cancel: 'Отмена' },
                    confirmProps: { color: 'red' },
                    onConfirm: () => deleteDraft.mutate(),
                  })}>Очистить</Button>
                </Group>
              </Group>
            </Alert>
          )}

          <Card withBorder p="sm" style={{ minHeight: 380 }}>
            <Stack gap="sm" mah="60vh" style={{ overflowY: 'auto' }}>
              {activeId !== null && messages.length === 0 && (
                <Stack gap="xs" align="center" py="xl">
                  <Title order={5}>Спросите что угодно о вакансии</Title>
                  <Text size="sm" c="dimmed" ta="center">Или начните с команды: / в поле ввода.</Text>
                  <SimpleGrid cols={{ base: 1, sm: 2 }} w="100%">
                    {chatCommands.map((c) => (
                      <PaperLine key={c.id} command={c} why={problem(c)} />
                    ))}
                  </SimpleGrid>
                </Stack>
              )}
              {messages.map((message) => (
                <ChatMessageView key={message.id} chatId={activeId!} message={message} actions={actions} />
              ))}
              {stream && (
                <>
                  {stream.user !== null && (
                    <Group justify="flex-end" gap={4}>
                      {stream.command && <Badge size="sm" variant="light">/{stream.command}</Badge>}
                      <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{stream.user}</Text>
                    </Group>
                  )}
                  <StreamingAnswer text={stream.text} error={stream.error} />
                </>
              )}
              <div ref={bottom} />
            </Stack>
          </Card>

          <Composer
            commands={chatCommands}
            presets={llmConfig.presets.map((p) => ({ value: p.id, label: p.name || p.id }))}
            presetId={headerPreset}
            onPreset={setPreset}
            busy={!!stream}
            draftKey={`${vacancyId}:${activeId ?? 'new'}`}
            problem={problem}
            onSend={send}
            onStop={() => abort.current?.abort()}
          />
        </Stack>
      </Group>

      <Modal opened={editing !== null} onClose={() => setEditing(null)} title="Изменить сообщение">
        <Stack gap="sm">
          <Textarea autosize minRows={3} maxRows={12} value={editText} onChange={(e) => setEditText(e.currentTarget.value)} data-autofocus />
          <Text size="xs" c="dimmed">Ответ создаст новую ветку; старая останется в переключателе версий.</Text>
          <Group justify="flex-end">
            <Button variant="subtle" onClick={() => setEditing(null)}>Отмена</Button>
            <Button disabled={!editText.trim()} onClick={() => void edit()}>Отправить</Button>
          </Group>
        </Stack>
      </Modal>

      <StartSessionModal
        vacancyId={vacancyId}
        opened={interview !== null}
        onClose={() => setInterview(null)}
        presetId={typeof interview?.preset_id === 'string' ? interview.preset_id : null}
        note={typeof interview?.wishes === 'string' ? interview.wishes : null}
      />
    </Stack>
  )
}

function PaperLine({ command, why }: { command: ChatCommandOut; why: string | null }) {
  return (
    <Box p="xs" style={{ border: '1px solid var(--mantine-color-default-border)', borderRadius: 8 }}>
      <Group gap={6} wrap="nowrap">
        <Text size="sm" fw={600}>/{command.id}</Text>
        <Text size="sm">{command.name}</Text>
        {why && <Badge size="xs" color="orange" variant="light">{why}</Badge>}
      </Group>
      {command.description && <Text size="xs" c="dimmed" mt={2}>{command.description}</Text>}
    </Box>
  )
}
