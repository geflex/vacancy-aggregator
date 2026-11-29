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
import { useQueryClient } from '@tanstack/react-query'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconExternalLink, IconPlus, IconTrash } from '@tabler/icons-react'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import {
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
} from '../../api/chat'
import type { ChatFilter } from '../../api/chat'
import { ApiError } from '../../api/client'
import { useCvVariants, useVacancy } from '../../api/hooks'
import { useLlmConfig } from '../../api/llm'
import type { Chat, ChatCommandOut, ChatEvent, ChatMessage } from '../../api/types'
import { ChatMessageView, StreamingAnswer } from './ChatMessageView'
import { ChatVacancyFilter } from './ChatVacancyFilter'
import { Composer } from './Composer'
import { VacancyContextSelect } from './VacancyContextSelect'
import { PageHeader } from '../PageHeader'
import { QueryStatus } from '../QueryStatus'
import { StartSessionModal } from '../interview/StartSessionModal'
import { LlmContextModal, type LlmContextTarget } from '../memory/LlmContextModal'
import { chatDraftKey, clearChatDraft, patchChatDraft, readChatDraft } from '../../lib/chatDraft'
import { formatDate, fromNow } from '../../lib/format'
import { useDiscardGuard } from '../../lib/unsaved'

const builtin = (id: string, name: string, description: string): ChatCommandOut => ({
  id, name, description, kind: 'prompt', enabled: true, in_chat: true,
  provider: null, model: null, params: {}, prompt: null, context: [],
  history: false, lang: 'auto', steps: {}, review: null, unavailable: null,
})

const BUILTIN: ChatCommandOut[] = [
  builtin('clear', 'Очистить контекст', 'История остаётся видимой, но следующие запросы идут без неё'),
  builtin('help', 'Команды', 'Список доступных команд'),
  builtin('memory', 'Память', 'открывает редактор памяти'),
  builtin('profile-extra', 'Доп. сведения', 'открывает редактор дополнительных сведений профиля'),
]

/** The built-ins that need no resume, command or vacancy (spec 053 §3.3). */
const ALWAYS = new Set(['clear', 'help', 'memory', 'profile-extra'])

interface Streaming {
  user: string | null
  command: string | null
  /** Server ids of the turn: the feed must not draw them a second time while it streams. */
  userId: number | null
  assistantId: number | null
  text: string
  error: string | null
}

export interface ChatWorkspaceProps {
  /** `vacancy` — the chats belong to a vacancy; `general` — the chats without one (spec 051). */
  mode: 'vacancy' | 'general'
  /** The chat's vacancy; null for a general chat. */
  vacancyId: number | null
  chatId: string | undefined
}

/** The chat page of a vacancy and the general chats: one screen, two context sources (spec 051 §6). */
export function ChatWorkspace({ mode, vacancyId, chatId }: ChatWorkspaceProps) {
  const general = mode === 'general'
  const basePath = general ? '/chats' : `/vacancies/${vacancyId}/chat`
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const wantsNew = params.get('new') === '1'
  // The list filter (issue #211): `all` on the general screen, this vacancy on its own screen.
  const rawVacancy = params.get('vacancy')
  const defaultFilter: ChatFilter = general ? 'all' : (vacancyId ?? 'all')
  const filter: ChatFilter =
    rawVacancy === 'all' || rawVacancy === 'none'
      ? rawVacancy
      : rawVacancy && /^\d+$/.test(rawVacancy)
        ? Number(rawVacancy)
        : defaultFilter
  const queries = useQueryClient()
  const config = useChatConfig()
  const llm = useLlmConfig()
  const chats = useChats(filter)
  const vacancy = useVacancy(vacancyId ?? 0, vacancyId !== null)
  const variants = useCvVariants()
  // Without a chat in the URL the screen opens a chat of its own kind, not the newest one of the
  // filtered list (an "all" list may hold another vacancy's chat).
  const own = chats.data?.find((c) => c.vacancy_id === vacancyId) ?? null
  const activeId = chatId ? Number(chatId) : wantsNew ? null : (own?.id ?? null)
  // The filter lives in the URL without a history step; links keep it and open a chat on its own
  // screen — the general one or the screen of its vacancy (issue #211).
  const pageQuery = (extra?: Record<string, string>) =>
    `?${new URLSearchParams({ vacancy: String(filter), ...extra }).toString()}`
  const chatPath = (item: Chat) =>
    item.vacancy_id === null
      ? `/chats/${item.id}${pageQuery()}`
      : `/vacancies/${item.vacancy_id}/chat/${item.id}${pageQuery()}`
  const setFilter = (value: ChatFilter) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        next.set('vacancy', String(value))
        return next
      },
      { replace: true },
    )
  const chat = useChat(activeId)
  const create = useCreateChat(vacancyId)
  const patch = usePatchChat()
  const remove = useDeleteChat()
  const activate = useActivateVersion()
  const saveDraft = useSaveMessageDraft(activeId ?? 0)
  const deleteDraft = useDeleteDraft(vacancyId ?? 0)
  const draft = useDraft(vacancyId ?? 0, vacancyId !== null && activeId !== null)

  const newDraftKey = chatDraftKey(vacancyId ?? 'general', 'new')
  const [newVariant, setNewVariant] = useState<number | null>(() => readChatDraft(newDraftKey).variant)
  const [newProvider, setNewProvider] = useState<string | null>(() => readChatDraft(newDraftKey).provider)
  const [newModel, setNewModel] = useState<string | null>(() => readChatDraft(newDraftKey).model)
  const [newContext, setNewContext] = useState<number | null>(() => readChatDraft(newDraftKey).vacancy)
  const [newContextTitle, setNewContextTitle] = useState<string | null>(() => readChatDraft(newDraftKey).vacancyTitle)
  // A stream belongs to its chat: switching chats must not draw one chat's answer in another
  // (issue #198). Each chat has at most one running turn.
  const [streams, setStreams] = useState<Record<number, Streaming>>({})
  const [editing, setEditing] = useState<ChatMessage | null>(null)
  const [editText, setEditText] = useState('')
  const [interview, setInterview] = useState<Record<string, unknown> | null>(null)
  const [title, setTitle] = useState('')
  const [seed, setSeed] = useState<{ id: string } | null>(null)
  // The memory/extra-profile editor: opened by the command's stream event or by a note's button.
  const [editor, setEditor] = useState<{ target: LlmContextTarget; seed: string } | null>(null)
  const closeEdit = useDiscardGuard(!!editing && editText !== editing.content, () => setEditing(null), {
    text: 'Изменения сообщения не отправлены.',
  })
  const aborts = useRef(new Map<number, AbortController>())
  // The chat on screen right now: a stream event of another chat opens no editor (spec 053 §3.3).
  const activeRef = useRef<number | null>(activeId)
  useEffect(() => {
    activeRef.current = activeId
  }, [activeId])
  const feed = useRef<HTMLDivElement | null>(null)
  // Whether the feed follows new content: false as soon as the user scrolls up (§10.2).
  const stick = useRef(true)
  // A feed resize (window, composer growing) keeps it at the bottom while the user follows.
  const feedResize = useRef<ResizeObserver | null>(null)
  const attachFeed = useCallback((node: HTMLDivElement | null) => {
    feedResize.current?.disconnect()
    feed.current = node
    if (!node) return
    feedResize.current = new ResizeObserver(() => {
      if (stick.current) node.scrollTop = node.scrollHeight
    })
    feedResize.current.observe(node)
  }, [])
  // The chat created from the new-chat screen: its draft's resume and model are now in the row.
  const createdChat = useRef<number | null>(null)

  const detail = chat.data
  // The header keeps the chat's name while its details load: the list already knows it.
  const listed = chats.data?.find((c) => c.id === activeId) ?? null
  useEffect(() => {
    setTitle(detail?.title ?? listed?.title ?? '')
  }, [detail, listed?.title])

  // A chat always opens on its own screen: a mismatched URL from a wide filter list goes to the
  // canonical one and keeps the filter (issue #211).
  useEffect(() => {
    if (!detail || detail.vacancy_id === vacancyId) return
    const path =
      detail.vacancy_id === null
        ? `/chats/${detail.id}`
        : `/vacancies/${detail.vacancy_id}/chat/${detail.id}`
    const search = new URLSearchParams({ vacancy: String(filter) }).toString()
    navigate(`${path}?${search}`, { replace: true })
  }, [detail, vacancyId, filter, navigate])

  // A different chat starts at its newest message.
  useEffect(() => {
    stick.current = true
  }, [activeId])

  // The feed scrolls by its own height, never by `scrollIntoView`: the page itself stays put and a
  // finished stream does not throw the feed back to the start (issue #180). Runs after every commit:
  // the feed may mount later than the chat data (other queries), and then the height is final.
  useLayoutEffect(() => {
    const el = feed.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  })

  const onFeedScroll = () => {
    const el = feed.current
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48
  }

  // A new chat's draft holds the chosen resume, provider, model and context vacancy until the chat exists.
  useEffect(() => {
    if (activeId !== null) return
    const stored = readChatDraft(newDraftKey)
    setNewVariant(stored.variant)
    setNewProvider(stored.provider)
    setNewModel(stored.model)
    setNewContext(stored.vacancy)
    setNewContextTitle(stored.vacancyTitle)
  }, [activeId, newDraftKey])

  useEffect(() => {
    if (activeId === null || createdChat.current !== activeId) return
    createdChat.current = null
    clearChatDraft(newDraftKey)
  }, [activeId, newDraftKey])

  if (config.data === undefined) return <QueryStatus query={config} />
  if (llm.data === undefined) return <QueryStatus query={llm} />
  if (chats.data === undefined) return <QueryStatus query={chats} />
  if (vacancy.data === undefined && vacancyId !== null) return <QueryStatus query={vacancy} />
  // The chat's own details load inside the feed: replacing the page here would unmount the header
  // and the composer on every new message — the flicker of issue #198.
  const loadingDetail = activeId !== null && detail === undefined

  const cfg = config.data
  const llmConfig = llm.data
  const allVariants = variants.data ?? []
  // The vacancy the header groups resumes by: the chat's own or the chosen context one (spec 051).
  const contextVacancy = general
    ? (detail ? detail.context_vacancy_id : (listed?.context_vacancy_id ?? newContext))
    : vacancyId
  const contextTitle = detail?.context_vacancy_title ?? newContextTitle
  const bound = allVariants.filter((v) => contextVacancy !== null && v.vacancy?.id === contextVacancy)
  // A draft may outlive a deleted resume or a provider removed from llm.yaml: fall back, not fail.
  const draftedVariant = newVariant !== null && allVariants.some((v) => v.id === newVariant) ? newVariant : null
  const providerExists = (id: string | null | undefined) => !!id && llmConfig.providers.some((p) => p.id === id)
  const firstModel = (id: string | null | undefined) => llmConfig.providers.find((p) => p.id === id)?.models[0]?.id ?? ''
  const chatDefaults = llmConfig.defaults.chat
  const fallbackProvider = cfg.default_provider ?? llmConfig.providers[0]?.id ?? null
  const draftedProvider = providerExists(newProvider) ? newProvider : null
  // While the chat's details load, the list row already knows its resume and model: the header
  // must not jump to another value in between. A general chat has no default resume: the profile.
  const headerVariant = detail
    ? detail.cv_variant_id ?? draftedVariant ?? (general ? null : (bound[0]?.id ?? null))
    : listed?.cv_variant_id ?? draftedVariant ?? (general ? null : (bound[0]?.id ?? null))
  const rowProvider = detail ? detail.provider_id : listed?.provider_id
  const rowModel = detail ? detail.model : listed?.model
  const providerCandidate = rowProvider ?? draftedProvider ?? chatDefaults?.provider ?? fallbackProvider
  const headerProvider = providerExists(providerCandidate) ? providerCandidate : fallbackProvider
  const defaultModel = chatDefaults?.provider === headerProvider ? chatDefaults?.model : undefined
  const headerModel = rowModel ?? newModel ?? defaultModel ?? firstModel(headerProvider)
  // A feed review is started from the feed: it needs the feed's filters, not a `/` command.
  const chatCommands = [
    ...BUILTIN,
    ...cfg.commands.filter((c) =>
      c.enabled &&
      c.kind !== 'feed_review' &&
      (c.in_chat === true || (c.in_chat === null && c.kind === 'prompt')),
    ),
  ]
  const effectiveVacancyId = vacancyId ?? contextVacancy

  const problem = (command: ChatCommandOut): string | null => {
    if (ALWAYS.has(command.id)) return null
    if (command.unavailable) return command.unavailable
    if (command.kind === 'feed_review') {
      return 'запускается кнопкой «Разобрать» в ленте'
    }
    // Feature commands open the vacancy's screens and create its records (spec 051 §3.3).
    if (general && command.kind !== 'prompt') return 'только в чате по вакансии'
    if (
      command.kind === 'prompt' &&
      (command.context.includes('vacancy') || command.context.includes('draft')) &&
      effectiveVacancyId === null
    ) {
      return 'выберите вакансию в шапке'
    }
    if (command.kind === 'tailor' || command.kind === 'cover_letter') {
      if (headerVariant === null) return 'нужен вариант резюме'
    }
    // A command's own provider/model wins over the chat's choice (spec 055 §7.2).
    const provider = command.provider ?? (command.kind === 'prompt' ? headerProvider : null)
    const model = command.model ?? (command.kind === 'prompt' ? headerModel : null)
    if (!provider) return 'выберите провайдера и модель'
    if (!model?.trim()) return 'выберите модель'
    if (!llmConfig.keys[provider]?.set) return 'нет ключа API провайдера'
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

  const streamEvents = (chatId: number, onEvent: (e: ChatEvent) => void) => (e: ChatEvent) => {
    const patch = (f: (s: Streaming) => Streaming) =>
      setStreams((all) => (all[chatId] ? { ...all, [chatId]: f(all[chatId]) } : all))
    if ('delta' in e) patch((s) => ({ ...s, text: s.text + e.delta }))
    else if ('error' in e) patch((s) => ({ ...s, error: e.error }))
    else if ('user_message' in e) patch((s) => ({ ...s, userId: e.user_message.id }))
    else if ('assistant_message_id' in e) patch((s) => ({ ...s, assistantId: e.assistant_message_id }))
    else if ('open' in e && activeRef.current === chatId) {
      setEditor({ target: e.open, seed: e.seed })
    }
    onEvent(e)
  }

  const finish = async (chatId: number, command: string | null) => {
    aborts.current.delete(chatId)
    // The stream stays on screen until the saved messages arrive: removing it first would shrink
    // the feed for a moment, and the scroll event would mistake it for "the user is at the bottom".
    // The new chat's id appears after navigation: invalidate the whole chat group, not one key.
    await queries.invalidateQueries({ queryKey: ['chat'] })
    if (!general) await queries.invalidateQueries({ queryKey: ['draft'] })
    // /cv-tailor may have created a variant under this vacancy (spec 045 §7.1): the header's
    // resume select must see it, or the new choice would have no label.
    if (command === 'cv-tailor') await queries.invalidateQueries({ queryKey: ['cv', 'variants'] })
    setStreams((all) => {
      const next = { ...all }
      delete next[chatId]
      return next
    })
    // A stopped stream is saved by the server a moment after the client goes away.
    window.setTimeout(() => {
      queries.invalidateQueries({ queryKey: ['chat'] })
      if (!general) queries.invalidateQueries({ queryKey: ['draft'] })
    }, 1200)
  }

  const run = async (chatId: number, text: string, command: string | null, parentId: number | null, modelOverride?: string) => {
    const controller = new AbortController()
    aborts.current.set(chatId, controller)
    stick.current = true
    setStreams((all) => ({
      ...all,
      [chatId]: { user: text, command, userId: null, assistantId: null, text: '', error: null },
    }))
    try {
      await sendMessage(
        chatId,
        {
          content: text,
          command,
          provider_id: headerProvider,
          model: (modelOverride ?? headerModel).trim() || null,
          parent_id: parentId,
        },
        streamEvents(chatId, () => undefined),
        controller.signal,
      )
    } catch (error) {
      fail(error)
    } finally {
      const sent = command ?? text.trim().match(/^\/([\w-]+)/)?.[1] ?? null
      await finish(chatId, sent)
    }
  }

  const send = async (text: string, command: string | null, modelOverride: string): Promise<boolean> => {
    if (activeId !== null && streams[activeId]) return false
    let id = activeId
    const targetModel = (modelOverride ?? headerModel).trim()
    try {
      if (id === null) {
        const created = await create.mutateAsync({
          cv_variant_id: headerVariant,
          provider_id: headerProvider,
          model: targetModel || null,
          ...(general ? { context_vacancy_id: newContext } : {}),
        })
        id = created.id
        createdChat.current = created.id
        activeRef.current = created.id
        // The header stays on screen while the details load: show the created chat's name at once.
        setTitle(created.title)
        navigate(`${basePath}/${id}${pageQuery()}`, { replace: true })
      } else if (targetModel !== headerModel) {
        // A model typed into the free field is the thread's choice from now on.
        patch.mutate({ id, model: targetModel })
      }
      await run(id, text, command, null, targetModel)
      return true
    } catch (error) {
      fail(error)
      return false
    }
  }

  const regenerate = async (message: ChatMessage) => {
    if (activeId === null || streams[activeId]) return
    const chatId = activeId
    const controller = new AbortController()
    aborts.current.set(chatId, controller)
    stick.current = true
    setStreams((all) => ({
      ...all,
      [chatId]: { user: null, command: null, userId: null, assistantId: null, text: '', error: null },
    }))
    try {
      await regenerateMessage(chatId, message.id, streamEvents(chatId, () => undefined), controller.signal)
    } catch (error) {
      fail(error)
    } finally {
      await finish(chatId, message.command_id)
    }
  }

  const edit = async () => {
    if (!editing || activeId === null || !editText.trim() || streams[activeId]) return
    const chatId = activeId
    const source = editing
    setEditing(null)
    const controller = new AbortController()
    aborts.current.set(chatId, controller)
    stick.current = true
    setStreams((all) => ({
      ...all,
      [chatId]: { user: editText, command: source.command_id, userId: null, assistantId: null, text: '', error: null },
    }))
    try {
      await sendMessage(
        chatId,
        { content: editText, command: null, provider_id: headerProvider, model: headerModel || null, parent_id: source.id },
        streamEvents(chatId, () => undefined),
        controller.signal,
      )
    } catch (error) {
      fail(error)
    } finally {
      await finish(chatId, source.command_id)
    }
  }

  const saveAsDraft = (message: ChatMessage) => {
    const current = draft.data
    const write = () => saveDraft.mutate(message.id, {
      onSuccess: () => notifications.show({ message: 'Сохранено в черновик сопроводительного' }),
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

  const openNew = () => navigate(`${basePath}${pageQuery({ new: '1' })}`)

  const confirmDelete = () =>
    modals.openConfirmModal({
      title: 'Удалить чат?',
      children: <Text size="sm">Сообщения чата удалятся. Адаптации, сопроводительные и сессии останутся в своих разделах.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(activeId!, {
        onSuccess: () => {
          notifications.show({ message: 'Чат удалён' })
          navigate(`${basePath}${pageQuery({ new: '1' })}`, { replace: true })
        },
      }),
    })

  const setVariant = (value: string | null) => {
    const variant = value ? Number(value) : null
    if (activeId !== null) {
      patch.mutate({ id: activeId, cv_variant_id: variant })
    } else {
      setNewVariant(variant)
      patchChatDraft(newDraftKey, { variant })
    }
  }

  const setProvider = (value: string) => {
    const model = firstModel(value)
    if (activeId !== null) {
      patch.mutate({ id: activeId, provider_id: value, model })
    } else {
      setNewProvider(value)
      setNewModel(model)
      patchChatDraft(newDraftKey, { provider: value, model })
    }
  }

  const setModel = (value: string) => {
    if (activeId !== null) {
      patch.mutate({ id: activeId, model: value })
    } else {
      setNewModel(value)
      patchChatDraft(newDraftKey, { model: value })
    }
  }

  const setContextVacancy = (id: number | null, label: string | null) => {
    setNewContextTitle(label)
    if (activeId !== null) {
      patch.mutate({ id: activeId, context_vacancy_id: id })
    } else {
      setNewContext(id)
      patchChatDraft(newDraftKey, { vacancy: id, vacancyTitle: label })
    }
  }

  const saveTitle = () => {
    const next = title.trim()
    if (activeId === null || !next || next === detail?.title) return
    patch.mutate({ id: activeId, title: next })
  }

  const pickCommand = (command: ChatCommandOut) => {
    if (problem(command)) return
    setSeed({ id: command.id })
  }

  const list = chats.data
  const filterTitle =
    typeof filter === 'number'
      ? (chats.data?.find((c) => c.vacancy_id === filter)?.vacancy_title ??
        (filter === vacancyId ? (vacancy.data?.title ?? null) : null))
      : null
  const messages = detail?.messages ?? []
  // Only the active chat's turn is drawn: a stream in another chat keeps running unseen.
  const stream = activeId !== null ? streams[activeId] : undefined
  // While a turn streams, its user message and running answer are already in the feed after the
  // new chat is fetched: draw them once, from the stream (issue #180).
  const hidden = new Set<number>()
  if (stream?.userId != null) hidden.add(stream.userId)
  if (stream?.assistantId != null) hidden.add(stream.assistantId)
  const shown = hidden.size ? messages.filter((m) => !hidden.has(m.id)) : messages
  const actions = {
    vacancyId: effectiveVacancyId,
    busy: !!stream,
    onRegenerate: (m: ChatMessage) => void regenerate(m),
    onEdit: (m: ChatMessage) => (setEditing(m), setEditText(m.content)),
    onActivate: (m: ChatMessage) => activate.mutate({ chatId: activeId!, messageId: m.siblings[0] }),
    onSaveDraft: saveAsDraft,
    onStartInterview: (artifact: Record<string, unknown>) => setInterview(artifact),
    onOpenEditor: (target: LlmContextTarget) => setEditor({ target, seed: '' }),
  }
  const resumeOptions = [
    ...(bound.length ? [{ group: 'Под вакансию', items: bound.map((v) => ({ value: String(v.id), label: v.name })) }] : []),
    ...(allVariants.filter((v) => !bound.some((b) => b.id === v.id)).length ? [{
      group: bound.length ? 'Другие' : 'Резюме',
      items: allVariants.filter((v) => !bound.some((b) => b.id === v.id)).map((v) => ({ value: String(v.id), label: v.name })),
    }] : []),
  ]
  const emptyTitle = general
    ? 'Спросите что угодно о профиле, опыте или планах'
    : 'Спросите что угодно о вакансии'
  const composerPlaceholder = general
    ? 'Спросите что угодно или начните с команды /'
    : undefined

  return (
    <Box className="chat-split">
      <PageHeader>{general ? 'Чаты' : `Чат: ${vacancy.data?.title ?? ''}`}</PageHeader>
      <Box className="chat-split-body">
        <Card withBorder p="xs" visibleFrom="md" className="chat-chats">
          <ChatVacancyFilter value={filter} vacancyTitle={filterTitle} onChange={setFilter} />
          <Button mt="xs" size="xs" variant="light" leftSection={<IconPlus size={14} />} fullWidth onClick={openNew}>
            Новый чат
          </Button>
          <Box className="chat-chats-list">
            <Stack gap={2} mt="xs">
              {list.map((item) => (
                <UnstyledButton key={item.id} component={Link} to={chatPath(item)}
                  p="xs" style={{ borderRadius: 8, background: item.id === activeId ? 'var(--va-col-bg)' : undefined }}>
                  <Text size="sm" fw={item.id === activeId ? 600 : 500} lineClamp={1}>{item.title}</Text>
                  {filter === 'all' && item.vacancy_title && (
                    <Text size="xs" c="dimmed" lineClamp={1} title={item.vacancy_title}>{item.vacancy_title}</Text>
                  )}
                  <Group gap={4} justify="space-between" wrap="nowrap">
                    <Text size="xs" c="dimmed" lineClamp={1}>{item.last_message ?? 'пусто'}</Text>
                    <Text size="xs" c="dimmed" style={{ flexShrink: 0 }}>{fromNow(item.last_message_at ?? item.created_at)}</Text>
                  </Group>
                </UnstyledButton>
              ))}
              {list.length === 0 && <Text size="sm" c="dimmed" p="xs">Чатов пока нет</Text>}
            </Stack>
          </Box>
        </Card>

        <Box className="chat-dialog">
          <Card withBorder p="sm">
            <Group gap="xs" wrap="wrap" align="flex-end">
              {activeId !== null ? (
                <TextInput size="xs" flex={1} miw={180} label="Название" value={title}
                  onChange={(e) => setTitle(e.currentTarget.value)} onBlur={saveTitle}
                  onKeyDown={(e) => e.key === 'Enter' && (e.currentTarget.blur(), saveTitle())} />
              ) : (
                <Badge size="lg" variant="light">Новый чат</Badge>
              )}
              {general && (
                <VacancyContextSelect value={contextVacancy} title={contextTitle}
                  onChange={setContextVacancy} />
              )}
              {general && contextVacancy !== null && (
                <Button size="xs" variant="light" leftSection={<IconExternalLink size={14} />}
                  component={Link} to={`/vacancies/${contextVacancy}`}>
                  Открыть вакансию
                </Button>
              )}
              <Select size="xs" label="Резюме" w={230} searchable clearable placeholder="Не выбран" value={headerVariant === null ? null : String(headerVariant)}
                onChange={setVariant} data={resumeOptions} />
              {headerVariant === null ? (
                <Tooltip label="Сначала выберите резюме">
                  <Box>
                    <Button size="xs" variant="light" leftSection={<IconExternalLink size={14} />} disabled>
                      Открыть резюме
                    </Button>
                  </Box>
                </Tooltip>
              ) : (
                <Button size="xs" variant="light" leftSection={<IconExternalLink size={14} />}
                  component={Link} to={`/cv/${headerVariant}`}>
                  Открыть резюме
                </Button>
              )}
              <Group gap={4} ml="auto">
                {!general && (
                  <Button size="xs" variant="subtle" component={Link} to={`/vacancies/${vacancyId}`}>К вакансии</Button>
                )}
                {activeId !== null && (
                  <Tooltip label="Удалить чат">
                    <ActionIcon variant="subtle" color="red" onClick={confirmDelete} loading={remove.isPending}>
                      <IconTrash size={16} />
                    </ActionIcon>
                  </Tooltip>
                )}
              </Group>
            </Group>
            <Box hiddenFrom="md" mt="xs">
              <ChatVacancyFilter value={filter} vacancyTitle={filterTitle} onChange={setFilter} />
            </Box>
            <Select mt="xs" size="xs" hiddenFrom="md" label="Чаты"
              value={activeId === null ? 'new' : String(activeId)}
              onChange={(v) => {
                if (!v) return
                if (v === 'new') openNew()
                else navigate(`${basePath}/${v}${pageQuery()}`)
              }}
              data={[{ value: 'new', label: 'Новый чат' }, ...list.map((c) => ({ value: String(c.id), label: c.title }))]} />
          </Card>

          {cfg.errors.length > 0 && (
            <Alert color="red" title="Ошибки llm.yaml — работает последняя валидная версия">
              {cfg.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
            </Alert>
          )}
          {cfg.warnings.length > 0 && (
            <Alert color="yellow" title="Предупреждения llm.yaml">
              {cfg.warnings.map((w) => <Text key={w} size="sm">{w}</Text>)}
            </Alert>
          )}

          {draft.data && activeId !== null && !general && (
            <Alert color="blue" variant="light" p="xs">
              <Group justify="space-between" wrap="nowrap">
                <Text size="sm" lineClamp={1}>Есть черновик сопроводительного · {formatDate(draft.data.updated_at)}</Text>
                <Group gap="xs">
                  <Anchor component={Link} to={`/vacancies/${vacancyId}?apply=1`} size="sm">Открыть отклик</Anchor>
                  <Button size="compact-xs" variant="subtle" color="gray" onClick={() => modals.openConfirmModal({
                    title: 'Очистить черновик?',
                    children: <Text size="sm">Текст черновика удалится. Сопроводительное отправленного отклика это не затронет.</Text>,
                    labels: { confirm: 'Очистить', cancel: 'Отмена' },
                    confirmProps: { color: 'red' },
                    onConfirm: () => deleteDraft.mutate(),
                  })}>Очистить</Button>
                </Group>
              </Group>
            </Alert>
          )}

          <Card withBorder p="sm" className="chat-feed-card">
            <Box ref={attachFeed} className="chat-feed" onScroll={onFeedScroll}>
              {loadingDetail && !stream && <QueryStatus query={chat} />}
              {!loadingDetail && shown.length === 0 && !stream && (
                <Stack gap="xs" align="center" className="chat-empty">
                  <Title order={5}>{emptyTitle}</Title>
                  <Text size="sm" c="dimmed" ta="center">Или начните с команды: / в поле ввода.</Text>
                  <SimpleGrid cols={{ base: 1, sm: 2 }} w="100%">
                    {chatCommands.map((c) => (
                      <CommandCard key={c.id} command={c} why={problem(c)} onPick={() => pickCommand(c)} />
                    ))}
                  </SimpleGrid>
                </Stack>
              )}
              {shown.map((message) => (
                <ChatMessageView key={message.id} chatId={activeId!} message={message} actions={actions} />
              ))}
              {stream && (
                <>
                  {stream.user !== null && (
                    <Box className="chat-msg chat-msg-user">
                      <Box className="chat-bubble">
                        <Box className="chat-msg-content">
                          <Box className="chat-msg-text" component="div">
                            {stream.command && <Badge className="chat-cmd-chip" size="sm" variant="light">/{stream.command}</Badge>}
                            {stream.user}
                          </Box>
                        </Box>
                      </Box>
                    </Box>
                  )}
                  <StreamingAnswer text={stream.text} error={stream.error} />
                </>
              )}
            </Box>
          </Card>

          <Card withBorder p="sm" className="chat-composer-card">
            <Composer
              commands={chatCommands}
              providers={llmConfig.providers}
              provider={headerProvider}
              model={headerModel}
              onProvider={setProvider}
              onModel={setModel}
              busy={!!stream}
              draftKey={activeId === null ? newDraftKey : chatDraftKey(vacancyId ?? 'general', activeId)}
              placeholder={composerPlaceholder}
              problem={problem}
              seed={seed}
              onSeedUsed={() => setSeed(null)}
              onSend={send}
              onStop={() => {
                if (activeId !== null) aborts.current.get(activeId)?.abort()
              }}
            />
          </Card>
        </Box>
      </Box>

      <Modal opened={editing !== null} onClose={closeEdit} title="Изменить сообщение">
        <Stack gap="sm">
          <Textarea autosize minRows={3} maxRows={12} value={editText} onChange={(e) => setEditText(e.currentTarget.value)} data-autofocus />
          <Text size="xs" c="dimmed">Ответ создаст новую ветку; старая останется в переключателе версий.</Text>
          <Group justify="flex-end">
            <Button variant="subtle" onClick={closeEdit}>Отмена</Button>
            <Button disabled={!editText.trim()} onClick={() => void edit()}>Отправить</Button>
          </Group>
        </Stack>
      </Modal>

      <StartSessionModal
        vacancyId={vacancyId ?? 0}
        opened={interview !== null}
        onClose={() => setInterview(null)}
        commandId={typeof interview?.command_id === 'string' ? interview.command_id : null}
        note={typeof interview?.wishes === 'string' ? interview.wishes : null}
      />

      <LlmContextModal
        target={editor?.target ?? 'memory'}
        seed={editor?.seed ?? ''}
        opened={editor !== null}
        onClose={() => setEditor(null)}
      />
    </Box>
  )
}

function CommandCard({ command, why, onPick }: { command: ChatCommandOut; why: string | null; onPick: () => void }) {
  return (
    <UnstyledButton className="chat-cmd-card" onClick={onPick} disabled={!!why}>
      <Group gap={6} wrap="wrap">
        <Text size="sm" fw={600} style={{ whiteSpace: 'nowrap' }}>/{command.id}</Text>
        <Text size="sm">{command.name}</Text>
        {why && <Badge size="xs" color="orange" variant="light">{why}</Badge>}
      </Group>
      {command.description && <Text size="xs" c="dimmed" mt={2}>{command.description}</Text>}
    </UnstyledButton>
  )
}
