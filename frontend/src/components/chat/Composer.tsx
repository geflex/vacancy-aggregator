import { ActionIcon, Autocomplete, Badge, Box, Button, CloseButton, Group, Paper, ScrollArea, Select, Stack, Text, Textarea, Tooltip } from '@mantine/core'
import { IconPlayerStop, IconSend } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'

import type { ChatCommandOut, LlmProvider } from '../../api/types'
import { clearChatDraft, patchChatDraft, readChatDraft } from '../../lib/chatDraft'
import { modelWarning } from '../../lib/llm'

interface Props {
  commands: ChatCommandOut[]
  providers: LlmProvider[]
  provider: string | null
  model: string | null
  onProvider: (id: string) => void
  onModel: (model: string) => void
  busy: boolean
  draftKey: string
  disabled?: boolean
  /** What the empty field says (the vacancy chat and the general chat differ, spec 051 §3.5). */
  placeholder?: string
  /** Why a command cannot run here (`null` — it can). */
  problem: (command: ChatCommandOut) => string | null
  /** A command picked outside the field (the empty chat's command cards). */
  seed: { id: string } | null
  /** The seed was read: it must not be picked again after a remount. */
  onSeedUsed: () => void
  onSend: (text: string, command: string | null, model: string) => Promise<boolean>
  onStop: () => void
}

/**
 * The chat's input (spec 045 §10.4): a multi-line field, the command hints on `/` that float over
 * the feed, a command chip and the draft kept in the browser per chat.
 */
export function Composer({ commands, providers, provider, model, onProvider, onModel, busy, draftKey, disabled, placeholder, problem, seed, onSeedUsed, onSend, onStop }: Props) {
  const [text, setText] = useState(() => readChatDraft(draftKey).text)
  const [command, setCommand] = useState<string | null>(() => readChatDraft(draftKey).command)
  const [modelText, setModelText] = useState(model ?? '')
  const [hints, setHints] = useState(false)
  const [active, setActive] = useState(0)
  const area = useRef<HTMLTextAreaElement | null>(null)
  const committedModel = useRef(model ?? '')

  // Switching chats restores that chat's own draft (spec 045 §10.4).
  useEffect(() => {
    const draft = readChatDraft(draftKey)
    setText(draft.text)
    setCommand(draft.command)
    setHints(false)
  }, [draftKey])

  // The model is typed freely: persist it on a pick or when the field loses focus, not per key.
  useEffect(() => {
    committedModel.current = model ?? ''
    setModelText(model ?? '')
  }, [model])
  const commitModel = () => {
    if (modelText === committedModel.current) return
    committedModel.current = modelText
    onModel(modelText)
  }

  // The draft survives leaving the page, a reload and a chat switch (§10.4). Only the text and the
  // command live here; the new chat's resume, provider and model are written by the page (same record).
  useEffect(() => {
    patchChatDraft(draftKey, { text, command })
  }, [draftKey, text, command])

  const query = text.startsWith('/') && !text.includes(' ') ? text.slice(1).toLowerCase() : null
  const shown = query === null ? [] : commands.filter((c) =>
    c.id.toLowerCase().includes(query) || c.name.toLowerCase().includes(query),
  )
  const selected = command ? commands.find((c) => c.id === command) : undefined
  const currentProvider = providers.find((p) => p.id === provider)
  const warning = modelWarning(currentProvider, modelText)

  const pick = (item: ChatCommandOut) => {
    if (problem(item)) return
    setCommand(item.id)
    setText('')
    setHints(false)
    setActive(0)
    area.current?.focus()
  }

  // A command card in the empty chat puts the command in the field, as if it were picked by «/».
  useEffect(() => {
    if (!seed) return
    const item = commands.find((c) => c.id === seed.id)
    if (item && !problem(item)) pick(item)
    // A new object on every pick: the same command can be chosen twice in a row.
    onSeedUsed()
  }, [seed])

  const submit = async () => {
    if (busy || disabled) return
    if (!command && !text.trim()) return
    const ok = await onSend(text, command, modelText)
    if (ok) {
      // Written back empty by the effect above; a new chat's resume/provider/model are cleared by the page.
      setText('')
      setCommand(null)
      clearChatDraft(draftKey)
    }
  }

  const key = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (hints && shown.length > 0) {
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setActive((i) => (i + 1) % shown.length)
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        setActive((i) => (i - 1 + shown.length) % shown.length)
        return
      }
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        pick(shown[active])
        return
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setHints(false)
        return
      }
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void submit()
    }
    if (e.key === 'Backspace' && text === '' && command) {
      e.preventDefault()
      setCommand(null)
    }
  }

  return (
    <Box pos="relative">
      {hints && query !== null && shown.length > 0 && (
        <Paper withBorder p={4} radius="md" shadow="md"
          style={{ position: 'absolute', left: 0, bottom: 'calc(100% + 8px)', width: 'min(560px, 100%)', zIndex: 30 }}>
          <ScrollArea.Autosize mah={260} scrollbars="y"
            styles={{ viewport: { overflowX: 'hidden' }, content: { minWidth: 0 } }}>
            <Stack gap={0}>
              {shown.map((item, i) => {
                const why = problem(item)
                // A truncated name/description/reason stays readable in the hint.
                const hint = [item.name, why ?? item.description].filter(Boolean).join(' · ')
                return (
                  <Tooltip key={item.id} label={hint} disabled={!hint} multiline maw={420}>
                    <Button variant={i === active ? 'light' : 'subtle'} color={i === active ? 'lavender' : 'gray'}
                      justify="flex-start" size="compact-sm" radius="sm" disabled={!!why}
                      onMouseEnter={() => setActive(i)} onClick={() => pick(item)}
                      style={{ width: '100%', minWidth: 0 }}
                      styles={{ inner: { overflow: 'hidden' }, label: { width: '100%', minWidth: 0 } }}>
                      <Group gap={6} wrap="nowrap" w="100%" style={{ minWidth: 0 }}>
                        <Text size="sm" fw={600} style={{ whiteSpace: 'nowrap', flexShrink: 0 }}>/{item.id}</Text>
                        <Text size="sm" truncate style={{ minWidth: 0 }}>{item.name}</Text>
                        {why ? (
                          <Text size="xs" c="orange" truncate maw="55%" style={{ marginLeft: 'auto', flexShrink: 0 }}>{why}</Text>
                        ) : item.description ? (
                          <Text size="xs" c="dimmed" truncate maw="55%" style={{ marginLeft: 'auto', flexShrink: 0 }}>{item.description}</Text>
                        ) : null}
                      </Group>
                    </Button>
                  </Tooltip>
                )
              })}
            </Stack>
          </ScrollArea.Autosize>
          <Group justify="space-between" gap="xs" px={8} pt={4}>
            <Text size="xs" c="dimmed">↑ ↓ — выбор · Enter — подставить · Esc — закрыть</Text>
            <Text size="xs" c="dimmed">{shown.length} из {commands.length}</Text>
          </Group>
        </Paper>
      )}
      <Stack gap={6}>
        {selected && (
          <Group gap={4}>
            <Badge size="sm" variant="light" rightSection={
              <CloseButton size="xs" onClick={() => setCommand(null)} aria-label="Убрать команду" />
            }>
              /{selected.id} · {selected.name}
            </Badge>
            <Text size="xs" c="dimmed">текст после команды — уточнение</Text>
          </Group>
        )}
        <Group align="flex-end" gap="xs" wrap="nowrap">
          <Textarea
            ref={area}
            flex={1}
            autosize
            minRows={1}
            maxRows={8}
            aria-label="Сообщение"
            placeholder={selected ? 'Уточнение к команде (необязательно)' : (placeholder ?? 'Спросите что угодно о вакансии или начните с команды /')}
            value={text}
            disabled={busy || disabled}
            styles={{ input: { minHeight: 36 } }}
            onChange={(e) => {
              setText(e.currentTarget.value)
              setHints(e.currentTarget.value.startsWith('/') && !e.currentTarget.value.includes(' '))
              setActive(0)
            }}
            onKeyDown={key}
          />
          <Select
            w={128}
            aria-label="Провайдер"
            placeholder="провайдер"
            value={provider}
            onChange={(v) => v && onProvider(v)}
            data={providers.map((p) => ({ value: p.id, label: p.name || p.id }))}
            disabled={busy || providers.length === 0}
            allowDeselect={false}
            comboboxProps={{ withinPortal: true }}
            styles={{ input: { minHeight: 36 } }}
          />
          <Autocomplete
            w={168}
            aria-label="Модель"
            placeholder="модель"
            value={modelText}
            onChange={setModelText}
            onBlur={commitModel}
            onOptionSubmit={(value) => {
              setModelText(value)
              if (value !== committedModel.current) {
                committedModel.current = value
                onModel(value)
              }
            }}
            data={(currentProvider?.models ?? []).map((m) => m.id)}
            disabled={busy || providers.length === 0}
            comboboxProps={{ withinPortal: true }}
            styles={{ input: { minHeight: 36 } }}
          />
          {busy ? (
            <Button h={36} color="red" variant="light" leftSection={<IconPlayerStop size={14} />} onClick={onStop}>
              Остановить
            </Button>
          ) : (
            <Tooltip label={disabled ? 'Сначала выберите вакансию' : 'Отправить (Enter)'}>
              <ActionIcon size={36} radius="md" variant="light" disabled={disabled || (!text.trim() && !command)} onClick={() => void submit()} aria-label="Отправить">
                <IconSend size={16} />
              </ActionIcon>
            </Tooltip>
          )}
        </Group>
        {warning && <Text size="xs" c="orange">{warning}. Свободный ввод сохраняется.</Text>}
        {selected?.model && (
          <Text size="xs" c="dimmed">
            модель команды важнее выбора чата: {selected.provider ?? provider} · {selected.model}
          </Text>
        )}
      </Stack>
    </Box>
  )
}
