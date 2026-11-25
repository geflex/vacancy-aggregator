import { ActionIcon, Badge, Button, CloseButton, Group, Paper, ScrollArea, Select, Stack, Text, Textarea, Tooltip } from '@mantine/core'
import { IconPlayerStop, IconSend } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'

import type { ChatCommandOut } from '../../api/types'

interface Props {
  commands: ChatCommandOut[]
  presets: { value: string; label: string }[]
  presetId: string | null
  onPreset: (id: string | null) => void
  busy: boolean
  draftKey: string
  disabled?: boolean
  /** Why a command cannot run here (`null` — it can). */
  problem: (command: ChatCommandOut) => string | null
  onSend: (text: string, command: string | null) => Promise<boolean>
  onStop: () => void
}

const storageKey = (draftKey: string) => `va-chat-draft:${draftKey}`

function restore(draftKey: string): { text: string; command: string | null } {
  try {
    const raw = localStorage.getItem(storageKey(draftKey))
    if (!raw) return { text: '', command: null }
    const data = JSON.parse(raw)
    return {
      text: typeof data.text === 'string' ? data.text : '',
      command: typeof data.command === 'string' ? data.command : null,
    }
  } catch {
    return { text: '', command: null }
  }
}

/**
 * The chat's input (spec 045 §10.4): a multi-line field, the command hints on `/`, a command chip
 * and the draft kept in the browser per chat.
 */
export function Composer({ commands, presets, presetId, onPreset, busy, draftKey, disabled, problem, onSend, onStop }: Props) {
  const [text, setText] = useState(() => restore(draftKey).text)
  const [command, setCommand] = useState<string | null>(() => restore(draftKey).command)
  const [hints, setHints] = useState(false)
  const [active, setActive] = useState(0)
  const area = useRef<HTMLTextAreaElement | null>(null)

  // Switching chats restores that chat's own draft (spec 045 §10.4).
  useEffect(() => {
    const draft = restore(draftKey)
    setText(draft.text)
    setCommand(draft.command)
    setHints(false)
  }, [draftKey])

  // The draft of the field survives leaving the page, a reload and a chat switch (§10.4).
  useEffect(() => {
    localStorage.setItem(storageKey(draftKey), JSON.stringify({ text, command }))
  }, [draftKey, text, command])

  const query = text.startsWith('/') && !text.includes(' ') ? text.slice(1).toLowerCase() : null
  const shown = query === null ? [] : commands.filter((c) =>
    c.id.toLowerCase().includes(query) || c.name.toLowerCase().includes(query),
  )
  const selected = command ? commands.find((c) => c.id === command) : undefined

  const pick = (item: ChatCommandOut) => {
    if (problem(item)) return
    setCommand(item.id)
    setText('')
    setHints(false)
    setActive(0)
    area.current?.focus()
  }

  const submit = async () => {
    if (busy || disabled) return
    if (!command && !text.trim()) return
    const ok = await onSend(text, command)
    if (ok) {
      setText('')
      setCommand(null)
      localStorage.removeItem(storageKey(draftKey))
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
    <Stack gap={6}>
      {hints && query !== null && shown.length > 0 && (
        <Paper withBorder p={4} radius="md">
          <ScrollArea.Autosize mah={260}>
            <Stack gap={0}>
              {shown.map((item, i) => {
                const why = problem(item)
                return (
                  <Tooltip key={item.id} label={why ?? item.description} disabled={!why && !item.description} multiline maw={420}>
                    <Button variant={i === active ? 'light' : 'subtle'} color={i === active ? 'lavender' : 'gray'}
                      justify="flex-start" size="compact-sm" disabled={!!why}
                      onMouseEnter={() => setActive(i)} onClick={() => pick(item)}
                      style={{ width: '100%' }}>
                      <Group gap={6} wrap="nowrap">
                        <Text size="sm" fw={600}>/{item.id}</Text>
                        <Text size="sm">{item.name}</Text>
                        {why && <Text size="xs" c="orange">{why}</Text>}
                      </Group>
                    </Button>
                  </Tooltip>
                )
              })}
            </Stack>
          </ScrollArea.Autosize>
        </Paper>
      )}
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
          placeholder={selected ? 'Уточнение к команде (необязательно)' : 'Спросите что угодно о вакансии или начните с команды /'}
          value={text}
          disabled={busy || disabled}
          onChange={(e) => {
            setText(e.currentTarget.value)
            setHints(e.currentTarget.value.startsWith('/') && !e.currentTarget.value.includes(' '))
            setActive(0)
          }}
          onKeyDown={key}
        />
        <Select
          size="xs"
          w={150}
          aria-label="Пресет"
          placeholder="Пресет"
          value={presetId}
          onChange={onPreset}
          data={presets}
          disabled={busy}
          clearable
        />
        {busy ? (
          <Button size="xs" color="red" variant="light" leftSection={<IconPlayerStop size={14} />} onClick={onStop}>
            Остановить
          </Button>
        ) : (
          <Tooltip label={disabled ? 'Сначала выберите вакансию' : 'Отправить (Enter)'}>
            <ActionIcon size="lg" variant="light" disabled={disabled || (!text.trim() && !command)} onClick={() => void submit()} aria-label="Отправить">
              <IconSend size={16} />
            </ActionIcon>
          </Tooltip>
        )}
      </Group>
    </Stack>
  )
}
