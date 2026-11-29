import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Box,
  Button,
  Code,
  Divider,
  Group,
  Loader,
  Popover,
  Stack,
  Text,
  Tooltip,
} from '@mantine/core'
import {
  IconArrowLeft,
  IconArrowRight,
  IconCopy,
  IconDeviceFloppy,
  IconInfoCircle,
  IconPencil,
  IconRefresh,
} from '@tabler/icons-react'
import { useQuery } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'
import Markdown from 'react-markdown'
import { Link } from 'react-router'

import { api } from '../../api/client'
import { useLlmContext } from '../../api/llmContext'
import type { ChatMessage, ChatMessageDetail } from '../../api/types'
import { formatDate } from '../../lib/format'
import { FeedReviewCard } from './FeedReviewCard'

export interface MessageActions {
  /** The chat's effective vacancy: absent in a general chat without one (spec 051 §3.3). */
  vacancyId: number | null
  busy: boolean
  onRegenerate: (message: ChatMessage) => void
  onEdit: (message: ChatMessage) => void
  onActivate: (message: ChatMessage) => void
  onSaveDraft: (message: ChatMessage) => void
  onStartInterview: (artifact: Record<string, unknown>) => void
  onOpenEditor: (target: 'memory' | 'profile-extra') => void
}

function Versions({ message, onActivate, busy }: {
  message: ChatMessage
  onActivate: (message: ChatMessage) => void
  busy: boolean
}) {
  const index = message.sibling_index
  const count = message.sibling_count
  const sibling = (offset: number) => message.siblings[index + offset]
  return (
    <Group gap={2} wrap="nowrap">
      <Tooltip label="Предыдущая версия">
        <ActionIcon size="xs" variant="subtle" color="gray" disabled={busy || index === 0}
          onClick={() => onActivate({ ...message, siblings: [sibling(-1)] })}>
          <IconArrowLeft size={12} />
        </ActionIcon>
      </Tooltip>
      <Text size="xs" c="dimmed" style={{ whiteSpace: 'nowrap' }}>{index + 1}/{count}</Text>
      <Tooltip label="Следующая версия">
        <ActionIcon size="xs" variant="subtle" color="gray" disabled={busy || index === count - 1}
          onClick={() => onActivate({ ...message, siblings: [sibling(1)] })}>
          <IconArrowRight size={12} />
        </ActionIcon>
      </Tooltip>
    </Group>
  )
}

function CopyButton({ text }: { text: string }) {
  return (
    <Tooltip label="Скопировать">
      <ActionIcon size="sm" variant="subtle" color="gray" onClick={() => void navigator.clipboard.writeText(text)}>
        <IconCopy size={14} />
      </ActionIcon>
    </Tooltip>
  )
}

/** The model, tokens, what went to the provider — on demand, so the branch stays small (§5.6). */
function Details({ chatId, message }: { chatId: number; message: ChatMessage }) {
  const [opened, setOpened] = useState(false)
  const detail = useQuery({
    queryKey: ['chat', 'message', chatId, message.id],
    queryFn: () => api<ChatMessageDetail>(`/chats/${chatId}/messages/${message.id}`),
    enabled: opened,
  })
  const doc = useLlmContext().data
  const d = detail.data
  const memory = d?.context.memory
  const extra = d?.context.profile_extra
  const memoryLine = memory?.included
    ? `Память: ${memory.chars} символов${memory.truncated ? ' (обрезано)' : ''}`
    : doc && !doc.memory_enabled
      ? 'Память выключена'
      : 'Память не задана'
  const usageKey =
    message.kind === 'cover_letter'
      ? 'cover_letter'
      : message.kind === 'tailor'
        ? 'tailor'
        : message.kind === 'interview'
          ? 'interview'
          : 'chats'
  const extraLine = extra?.included
    ? `Доп. сведения: ${extra.chars} символов${extra.truncated ? ' (обрезано)' : ''}`
    : doc && !doc.usage[usageKey]
      ? 'Доп. сведения выключены'
      : doc?.profile_extra.trim()
        ? 'Доп. сведения не добавлены'
        : 'Доп. сведения не заданы'
  return (
    <Popover opened={opened} onChange={setOpened} width={560} position="bottom-start" shadow="md" withArrow>
      <Popover.Target>
        <Tooltip label="Что ушло провайдеру">
          <ActionIcon size="sm" variant="subtle" color="gray" onClick={() => setOpened((o) => !o)}>
            <IconInfoCircle size={14} />
          </ActionIcon>
        </Tooltip>
      </Popover.Target>
      <Popover.Dropdown>
        {!d ? <Loader size="xs" /> : (
          <Stack gap="xs">
            <Group gap="xs" wrap="wrap">
              <Badge size="sm" variant="light">
                {d.command_id ?? (d.preset_id ? `${d.preset_id} · старый пресет` : 'без команды')}
              </Badge>
              <Text size="xs" c="dimmed">{d.provider_id} · {d.model}</Text>
              <Text size="xs" c="dimmed">{formatDate(d.created_at)}</Text>
            </Group>
            <Text size="xs" c="dimmed">
              токены: {d.input_tokens ?? '—'} / {d.output_tokens ?? '—'} · {d.duration_ms ?? '—'} мс ·
              {' '}история: {d.context.history_sent ?? 0}
              {d.context.history_dropped ? ` (опущено ${d.context.history_dropped})` : ''}
            </Text>
            <Text size="xs" c="dimmed">{memoryLine}</Text>
            <Text size="xs" c="dimmed">{extraLine}</Text>
            {message.kind === 'cover_letter' && message.artifact?.generation_id != null && (
              <Anchor component={Link} to="/generations" size="xs">
                Открыть генерацию
              </Anchor>
            )}
            {message.kind === 'tailor'
              && message.artifact?.adaptation_id != null
              && message.artifact?.variant_id != null && (
                <Anchor
                  component={Link}
                  to={`/cv/${message.artifact.variant_id}/tailor?adaptation=${message.artifact.adaptation_id}`}
                  size="xs"
                >
                  Открыть адаптацию
                </Anchor>
              )}
            {Object.keys(d.params).length > 0 && (
              <Text size="xs" c="dimmed">{Object.entries(d.params).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(' · ')}</Text>
            )}
            <div>
              <Text size="xs" fw={600}>Системная инструкция и контекст</Text>
              <Code block mah={320} style={{ overflow: 'auto', whiteSpace: 'pre-wrap' }}>{d.system_prompt}</Code>
            </div>
          </Stack>
        )}
      </Popover.Dropdown>
    </Popover>
  )
}

function AssistantActions({ chatId, message, actions }: {
  chatId: number
  message: ChatMessage
  actions: MessageActions
}) {
  const canRetry = message.status !== 'running'
  const isLetter = message.kind === 'cover_letter'
  const draftUpdated = message.artifact?.draft_updated === true
  return (
    <Group gap={2}>
      <CopyButton text={message.content} />
      {canRetry && (
        <Tooltip label="Повторить: новая версия ответа">
          <ActionIcon size="sm" variant="subtle" color="gray" disabled={actions.busy}
            onClick={() => actions.onRegenerate(message)}>
            <IconRefresh size={14} />
          </ActionIcon>
        </Tooltip>
      )}
      {actions.vacancyId !== null && message.status === 'done' && message.content.trim() && (!isLetter || !draftUpdated) && (
        <Tooltip label={isLetter ? 'Сделать черновиком сопроводительного' : 'Сохранить как черновик сопроводительного'}>
          <ActionIcon size="sm" variant="subtle" color="gray" onClick={() => actions.onSaveDraft(message)}>
            <IconDeviceFloppy size={14} />
          </ActionIcon>
        </Tooltip>
      )}
      <Details chatId={chatId} message={message} />
    </Group>
  )
}

/** The result of a feature command: a compact block inside the answer's bubble, not markdown. */
function CardContent({ message, actions }: { message: ChatMessage; actions: MessageActions }) {
  if (message.kind === 'tailor') {
    const adaptationId = message.artifact?.adaptation_id
    const variantId = message.artifact?.variant_id
    return (
      <Stack gap="xs">
        <Text size="sm" fw={500}>{message.content || 'Адаптация резюме'}</Text>
        {adaptationId != null && variantId != null && (
          <Group>
            <Button size="xs" variant="light" component={Link}
              to={`/cv/${variantId}/tailor?adaptation=${adaptationId}`}>
              Открыть адаптацию
            </Button>
          </Group>
        )}
        {message.status === 'error' && <Text size="xs" c="red">{message.error}</Text>}
      </Stack>
    )
  }
  if (message.kind === 'interview') {
    return (
      <Stack gap="xs">
        <Text size="sm" fw={500}>{message.content}</Text>
        <Group>
          <Button size="xs" variant="light" onClick={() => actions.onStartInterview(message.artifact ?? {})}>
            Настроить сессию
          </Button>
        </Group>
      </Stack>
    )
  }
  return null
}

/** The action row inside a bubble: statuses, versions and buttons, shown on hover/focus (§10.3). */
function MessageActionsRow({ children }: { children: ReactNode }) {
  return (
    <Group className="chat-msg-actions" gap={2} wrap="nowrap">
      {children}
    </Group>
  )
}

export function ChatMessageView({ chatId, message, actions }: {
  chatId: number
  message: ChatMessage
  actions: MessageActions
}) {
  if (message.kind === 'feed_review') {
    const runId = Number(message.artifact?.feed_review_id)
    return (
      <Box className="chat-note">
        {Number.isFinite(runId) && runId > 0 ? (
          <FeedReviewCard runId={runId} />
        ) : (
          <Text size="sm" c="red">Разбор ленты недоступен</Text>
        )}
      </Box>
    )
  }
  if (message.role === 'note') {
    if (message.kind === 'clear') {
      return <Divider my="xs" label={message.content} labelPosition="center" />
    }
    if (message.kind === 'memory' || message.kind === 'profile_extra') {
      const target = message.kind === 'memory' ? 'memory' : 'profile-extra'
      return (
        <Box className="chat-note">
          <Group justify="space-between" gap="xs" wrap="nowrap">
            <Text size="sm" fw={500}>{message.content}</Text>
            <Button size="compact-xs" variant="light" onClick={() => actions.onOpenEditor(target)}>
              Открыть
            </Button>
          </Group>
        </Box>
      )
    }
    return (
      <Box className="chat-note">
        <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{message.content}</Text>
      </Box>
    )
  }
  if (message.role === 'user') {
    return (
      <Box className="chat-msg chat-msg-user">
        <Box className="chat-bubble">
          <Box className="chat-msg-content">
            <Box className="chat-msg-text" component="div">
              {message.command_id && <Badge className="chat-cmd-chip" size="sm" variant="light">/{message.command_id}</Badge>}
              {message.content}
            </Box>
          </Box>
          <MessageActionsRow>
            {message.sibling_count > 1 && <Versions message={message} onActivate={actions.onActivate} busy={actions.busy} />}
            <Box style={{ flex: 1 }} />
            <Tooltip label={`Изменить (${formatDate(message.created_at)})`}>
              <ActionIcon size="xs" variant="subtle" color="gray" onClick={() => actions.onEdit(message)}>
                <IconPencil size={12} />
              </ActionIcon>
            </Tooltip>
          </MessageActionsRow>
        </Box>
      </Box>
    )
  }
  const isCard = message.kind === 'tailor' || message.kind === 'interview'
  const draftUpdated = message.artifact?.draft_updated === true
  return (
    <Box className="chat-msg chat-msg-bot">
      <Box className="chat-bubble">
        <Box className="chat-msg-content">
          {isCard ? <CardContent message={message} actions={actions} /> : message.status === 'error' && !message.content ? (
            <Alert color="red" title="Ошибка">{message.error}</Alert>
          ) : message.kind === 'cover_letter' ? (
            <Stack gap="xs">
              <Box className="chat-letter">{message.content}</Box>
              <Group gap="xs">
                {actions.vacancyId !== null && (
                  <Button size="xs" variant="light" component={Link} to={`/vacancies/${actions.vacancyId}?apply=1`}>
                    Открыть отклик
                  </Button>
                )}
                {message.status === 'done' && draftUpdated && (
                  <Badge size="sm" variant="light" color="green">черновик обновлён</Badge>
                )}
              </Group>
            </Stack>
          ) : (
            <div className="chat-markdown">
              <Markdown>{message.content}</Markdown>
            </div>
          )}
          {message.status === 'error' && message.content && (
            <Text size="xs" c="red" mt={6}>Ошибка: {message.error}. Частичный текст сохранён.</Text>
          )}
          {message.artifact?.draft === true && <Text size="xs" c="dimmed" mt={4}>сохранено в черновик</Text>}
        </Box>
        <MessageActionsRow>
          {message.status === 'running' && (
            <Group gap={4} wrap="nowrap">
              <Loader size="xs" />
              <Text size="xs" c="dimmed">генерирует…</Text>
            </Group>
          )}
          {message.error && message.status === 'error' && <Badge size="sm" color="red">ошибка</Badge>}
          {message.status === 'stopped' && <Badge size="sm" color="yellow">остановлено</Badge>}
          {message.sibling_count > 1 && <Versions message={message} onActivate={actions.onActivate} busy={actions.busy} />}
          <Box style={{ flex: 1 }} />
          {message.status !== 'running' && <AssistantActions chatId={chatId} message={message} actions={actions} />}
        </MessageActionsRow>
      </Box>
    </Box>
  )
}

/** The answer while it streams: one bubble, one spinner — no buttons until it is done. */
export function StreamingAnswer({ text, error }: { text: string; error: string | null }) {
  return (
    <Box className="chat-msg chat-msg-bot">
      <Box className="chat-bubble">
        <Box className="chat-msg-content">
          {error ? <Alert color="red">{error}</Alert> : (
            <div className="chat-markdown"><Markdown>{text}</Markdown></div>
          )}
        </Box>
        <Group className="chat-msg-actions" gap={4} wrap="nowrap">
          <Loader size="xs" />
          <Text size="xs" c="dimmed">{error ? 'ошибка' : 'генерирует…'}</Text>
        </Group>
      </Box>
    </Box>
  )
}
