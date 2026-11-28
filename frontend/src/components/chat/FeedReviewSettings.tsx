import { Alert, Anchor, Card, Group, MultiSelect, NumberInput, Stack, Switch, Text, Title } from '@mantine/core'
import { Link } from 'react-router'

import { PLATFORM_LABELS } from '../../lib/format'
import type { Doc } from '../../lib/settings'
import { SaveButtons } from '../SettingsForm'

type Set = (path: string, value: unknown, keepNull?: boolean) => void

const DEFAULTS = {
  max_items: 50,
  skip_reviewed: true,
  no_tailor_platforms: ['hh'],
  confirm: { hide: true, priority: true, notes: true, delete: true, metadata: true },
}

/** Настройки → Чат: разбор ленты (spec 052 §6.3). */
export function FeedReviewSettings({ doc, set, dirty, saving, onSave, onCancel }: {
  doc: Doc
  set: Set
  dirty: boolean
  saving: boolean
  onSave: () => void
  onCancel: () => void
}) {
  const value = { ...DEFAULTS, ...(doc.feed_review as Record<string, unknown> | undefined) }
  const confirm = {
    ...DEFAULTS.confirm,
    ...((value.confirm as Record<string, boolean> | undefined) ?? {}),
  }
  const toggle = (kind: keyof typeof confirm) =>
    set(`feed_review.confirm.${kind}`, !confirm[kind])
  return (
    <Card withBorder>
      <Group justify="space-between" mb="sm">
        <Title order={5}>Разбор ленты: параметры прогона</Title>
        <SaveButtons dirty={dirty} saving={saving} onSave={onSave} onCancel={onCancel} />
      </Group>
      <Stack gap="sm">
        <NumberInput
          size="xs"
          label="Вакансий за прогон"
          description="1–500; остальные попадут в следующий запуск"
          min={1}
          max={500}
          value={value.max_items as number}
          onChange={(v) =>
            typeof v === 'number' && set('feed_review.max_items', v)
          }
        />
        <Switch
          size="xs"
          label="Пропускать уже разобранные"
          description="Без изменений у работодателя и состава группы"
          checked={Boolean(value.skip_reviewed)}
          onChange={(e) => set('feed_review.skip_reviewed', e.currentTarget.checked)}
        />
        <MultiSelect
          size="xs"
          label="Платформы без адаптации"
          data={Object.entries(PLATFORM_LABELS)
            .filter(([id]) => id !== 'telegraph' && id !== 'manual')
            .map(([id, label]) => ({ value: id, label }))}
          value={(value.no_tailor_platforms as string[]) ?? []}
          onChange={(v) => set('feed_review.no_tailor_platforms', v)}
        />
        <Text size="sm" fw={500}>Подтверждение действий</Text>
        {([
          ['hide', 'Скрытие'],
          ['priority', 'Приоритет'],
          ['notes', 'Заметки'],
          ['delete', 'Удаление'],
          ['metadata', 'Метаданные'],
        ] as const).map(([kind, label]) => (
          <Switch
            key={kind}
            size="xs"
            label={label}
            checked={confirm[kind]}
            onChange={() => toggle(kind)}
          />
        ))}
        {!confirm.delete && (
          <Alert color="red" title="Удаление без подтверждения">
            Мусорные вакансии будут удаляться сразу после решения. Отменить удаление нельзя.
          </Alert>
        )}
        <Text size="xs" c="dimmed">
          Эти параметры хранятся в settings.yaml и сохраняются своей кнопкой. Модель, параметры
          запроса и промпты команды — в команде{' '}
          <Anchor component={Link} to="/settings/chat" size="xs">feed-review</Anchor> в таблице
          ниже (chat.yaml, своя кнопка «Сохранить»). Ключ провайдера — в{' '}
          <Anchor component={Link} to="/settings/llm" size="xs">настройках LLM</Anchor>.
        </Text>
      </Stack>
    </Card>
  )
}
