import { Alert, Button, Card, Group, SimpleGrid, Stack, Switch, Text, Title } from '@mantine/core'
import { useState } from 'react'

import { ApiError } from '../../api/client'
import { useLlmContext, useSaveLlmContext } from '../../api/llmContext'
import type { LlmContext, LlmContextUsage } from '../../api/types'
import { QueryStatus } from '../QueryStatus'
import { LlmContextModal, type LlmContextTarget } from './LlmContextModal'

const USAGE: { key: keyof LlmContextUsage; label: string }[] = [
  { key: 'chats', label: 'В чатах' },
  { key: 'cover_letter', label: 'В сопроводительном' },
  { key: 'tailor', label: 'В адаптации резюме' },
  { key: 'interview', label: 'В подготовке к интервью' },
]

function Preview({ text, limit }: { text: string; limit: number }) {
  const body = text.trim()
  if (!body) return <Text size="sm" c="dimmed">не задано</Text>
  return (
    <>
      <Text size="sm" lineClamp={4} title={body} style={{ whiteSpace: 'pre-wrap' }}>
        {body}
      </Text>
      <Text size="xs" c={body.length > limit ? 'orange' : 'dimmed'}>
        символов: {body.length} · в контекст уйдёт {Math.min(body.length, limit)}
      </Text>
      {body.length > limit && (
        <Text size="xs" c="orange">
          Текст длиннее бюджета: в запрос уйдёт начало с пометкой «обрезано».
        </Text>
      )}
    </>
  )
}

/** «Настройки → Память» (spec 053 §7.1): the memory, the extra profile and their checkboxes. */
export function MemoryTab({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const context = useLlmContext()
  const save = useSaveLlmContext()
  const [editing, setEditing] = useState<LlmContextTarget | null>(null)
  if (context.data === undefined) return <QueryStatus query={context} />
  const doc = context.data

  const write = (patch: Partial<LlmContext>) => {
    const body = {
      memory: doc.memory,
      memory_enabled: doc.memory_enabled,
      profile_extra: doc.profile_extra,
      usage: doc.usage,
      version: doc.version,
      ...patch,
    }
    save.mutate(body, {
      onError: (error) => {
        if ((error as ApiError).status === 409) void context.refetch()
      },
    })
  }

  return (
    <Stack>
      {save.error && (
        <Alert color="red" title="Не удалось сохранить">
          {(save.error as ApiError).message}
        </Alert>
      )}
      <Card withBorder>
        <Group justify="space-between" mb="xs">
          <Title order={5}>Память</Title>
          <Switch
            size="xs"
            label="Учитывать память"
            checked={doc.memory_enabled}
            onChange={(e) => write({ memory_enabled: e.currentTarget.checked })}
          />
        </Group>
        <Preview text={doc.memory} limit={doc.limits.memory_chars} />
        <Group justify="space-between" mt="sm" gap="xs">
          <Text size="xs" c="dimmed" maw={760}>
            Действует на все чаты, письмо, адаптацию и подготовку со следующего запроса. Прошлые
            сообщения и артефакты не переписываются.
          </Text>
          <Button size="xs" variant="light" onClick={() => setEditing('memory')}>
            Редактировать
          </Button>
        </Group>
      </Card>
      <Card withBorder>
        <Group justify="space-between" mb="xs">
          <Title order={5}>Дополнительные сведения профиля</Title>
          <Button size="xs" variant="light" onClick={() => setEditing('profile-extra')}>
            Редактировать
          </Button>
        </Group>
        <Preview text={doc.profile_extra} limit={doc.limits.profile_extra_chars} />
        <SimpleGrid cols={{ base: 1, sm: 2 }} mt="sm" spacing="xs">
          {USAGE.map(({ key, label }) => (
            <Switch
              key={key}
              size="xs"
              label={label}
              checked={doc.usage[key]}
              onChange={(e) => write({ usage: { ...doc.usage, [key]: e.currentTarget.checked } })}
            />
          ))}
        </SimpleGrid>
        <Text size="xs" c="dimmed" mt="xs">
          Примеры разделов: «Пет-проекты», «Ценности», «Чего хочу от работы», «Ответы на частые
          вопросы». Заголовки внутри — просто текст; выборочность — только галочки выше.
        </Text>
        <Text size="xs" c="orange" mt="xs">
          Не вносите контакты и лишние личные данные: текст уйдёт провайдеру.
        </Text>
      </Card>
      <LlmContextModal
        target={editing ?? 'memory'}
        opened={editing !== null}
        onClose={() => setEditing(null)}
        onDirtyChange={onDirtyChange}
      />
    </Stack>
  )
}
