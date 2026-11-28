import { Alert, Anchor, Button, Group, Modal, Stack, Text, Textarea } from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { ApiError } from '../../api/client'
import { useLlmContext, useSaveLlmContext } from '../../api/llmContext'
import type { LlmContext } from '../../api/types'
import { useDiscardGuard } from '../../lib/unsaved'

export type LlmContextTarget = 'memory' | 'profile-extra'

const TITLES: Record<LlmContextTarget, string> = {
  memory: 'Память',
  'profile-extra': 'Дополнительные сведения профиля',
}

const HINTS: Record<LlmContextTarget, string> = {
  memory:
    'Постоянные инструкции для всех чатов, письма, адаптации и подготовки к интервью. Действуют со следующего запроса; прошлые сообщения не переписываются.',
  'profile-extra':
    'Факты, которых нет в резюме: пет-проекты, ценности, чего хочу от работы, ответы на частые вопросы. Заголовки внутри — просто текст.',
}

const PLACEHOLDERS: Record<LlmContextTarget, string> = {
  memory: 'Не предлагать геймдев. Письма всегда на английском. Не упоминать текущего работодателя.',
  'profile-extra':
    'Пет-проекты\n- Телеграм-бот для учёта расходов\n\nЦенности\n- Прозрачность решений\n\nЧего хочу от работы\n- Продукт с живыми пользователями',
}

const SAVED: Record<LlmContextTarget, string> = {
  memory: 'Память сохранена',
  'profile-extra': 'Дополнительные сведения профиля сохранены',
}

function valueOf(doc: LlmContext, target: LlmContextTarget): string {
  return target === 'memory' ? doc.memory : doc.profile_extra
}

function limitOf(doc: LlmContext, target: LlmContextTarget): number {
  return target === 'memory' ? doc.limits.memory_chars : doc.limits.profile_extra_chars
}

/** The shared editor of the memory and the extra profile (spec 053 §7.2). */
export function LlmContextModal({
  target,
  seed,
  opened,
  onClose,
  onDirtyChange,
}: {
  target: LlmContextTarget
  /** The text after `/memory` or `/profile-extra`: appended as a new paragraph. */
  seed?: string | null
  opened: boolean
  onClose: () => void
  /** Whether the modal holds unsaved text, for the page's leave guard. */
  onDirtyChange?: (dirty: boolean) => void
}) {
  const doc = useLlmContext()
  const save = useSaveLlmContext()
  const [text, setText] = useState('')
  const [base, setBase] = useState('')
  const [stale, setStale] = useState(false)
  const area = useRef<HTMLTextAreaElement | null>(null)
  const applied = useRef<string | null>(null)

  useEffect(() => {
    if (!opened) {
      applied.current = null
      return
    }
    if (!doc.data) return
    const key = `${target}:${seed ?? ''}`
    if (applied.current === key) return
    applied.current = key
    const current = valueOf(doc.data, target)
    setBase(current)
    const addition = (seed ?? '').trim()
    const next =
      addition && !current.includes(addition)
        ? current.trim()
          ? `${current.trim()}\n\n${addition}`
          : addition
        : current
    setText(next)
    setStale(false)
    save.reset()
    window.setTimeout(() => {
      area.current?.focus()
      const end = area.current?.value.length ?? 0
      area.current?.setSelectionRange(end, end)
    }, 0)
  }, [opened, doc.data, target, seed, save])

  const dirty = opened && text !== base
  const guardedClose = useDiscardGuard(dirty, onClose)
  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])

  const data = doc.data
  const limit = data ? limitOf(data, target) : 0
  const title = TITLES[target]

  const submit = () => {
    if (!data) return
    save.mutate(
      {
        memory: target === 'memory' ? text : data.memory,
        memory_enabled: data.memory_enabled,
        profile_extra: target === 'profile-extra' ? text : data.profile_extra,
        usage: data.usage,
        version: data.version,
      },
      {
        onSuccess: () => {
          notifications.show({ message: SAVED[target] })
          onDirtyChange?.(false)
          onClose()
        },
        onError: (error) => {
          if ((error as ApiError).status === 409) setStale(true)
        },
      },
    )
  }

  const reload = async () => {
    const fresh = await doc.refetch()
    if (fresh.data) {
      const current = valueOf(fresh.data, target)
      setBase(current)
      setText(current)
      setStale(false)
      save.reset()
    }
  }

  const error = save.error as ApiError | null
  return (
    <Modal opened={opened} onClose={guardedClose} title={title} size="lg">
      <Stack gap="sm">
        {stale && (
          <Alert color="orange" title="Документ изменился после открытия">
            <Stack gap="xs">
              <Text size="sm">
                Текст сохранён в другом месте. Загрузите актуальный — правки в этом окне пропадут.
              </Text>
              <Group gap="xs">
                <Button size="xs" variant="light" color="orange" onClick={() => void reload()}>
                  Загрузить заново
                </Button>
                <Button size="xs" variant="subtle" color="gray" onClick={() => setStale(false)}>
                  Отмена
                </Button>
              </Group>
            </Stack>
          </Alert>
        )}
        {error && !stale && (
          <Alert color="red" title="Не удалось сохранить">
            {error.message}
          </Alert>
        )}
        {target === 'memory' && data?.memory_enabled === false && (
          <Alert color="gray" variant="light" p="xs">
            <Text size="xs">
              Память выключена: текст сохранится, но не будет добавлен в запросы.{' '}
              <Anchor component={Link} to="/settings/memory" size="xs">
                Включить
              </Anchor>
            </Text>
          </Alert>
        )}
        <Text size="xs" c="dimmed">
          {HINTS[target]}
        </Text>
        {target === 'profile-extra' && (
          <Text size="xs" c="orange">
            Не вносите контакты и лишние личные данные: текст уйдёт провайдеру.
          </Text>
        )}
        <Textarea
          ref={area}
          autosize
          minRows={12}
          maxRows={30}
          value={text}
          placeholder={PLACEHOLDERS[target]}
          onChange={(e) => setText(e.currentTarget.value)}
          disabled={!data}
        />
        <Group justify="space-between" gap="xs">
          <Text size="xs" c={text.length > limit ? 'orange' : 'dimmed'}>
            {text.length} символов
            {data ? ` · в контекст уйдёт ${Math.min(text.length, limit)}` : ''}
            {data && text.length > limit ? ` · текст обрежется до ${limit}` : ''}
          </Text>
          <Group gap="xs">
            <Button size="xs" variant="subtle" onClick={guardedClose}>
              Отмена
            </Button>
            <Button size="xs" loading={save.isPending} disabled={!data || !dirty} onClick={submit}>
              Сохранить
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  )
}
