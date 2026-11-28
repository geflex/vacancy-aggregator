import {
  Alert,
  Anchor,
  Badge,
  Button,
  Checkbox,
  Group,
  MultiSelect,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'

import {
  useApplyFeedReview,
  useCvVariants,
  useFeedReview,
  useFeedReviewItemAction,
  useFeedReviewItems,
  useFinishFeedReview,
  useRejectFeedReview,
  useUndoFeedReviewAction,
} from '../../api/hooks'
import type { FeedReviewAction, FeedReviewItem, HideReason } from '../../api/types'
import { HIDE_REASONS } from '../../lib/hideReasons'
import { ItemAccordion } from '../ItemAccordion'
import { QueryStatus } from '../QueryStatus'

const GROUPS = [
  { id: 'hide', title: 'Скрыть' },
  { id: 'delete', title: 'Удалить' },
  { id: 'high', title: 'Высокий приоритет' },
  { id: 'medium', title: 'Средний' },
  { id: 'low', title: 'Низкий' },
  { id: 'notes', title: 'Заметки' },
  { id: 'metadata', title: 'Метаданные' },
  { id: 'pending', title: 'Ждут подтверждения' },
  { id: 'skipped', title: 'Пропущено' },
  { id: 'errors', title: 'Ошибки' },
  { id: 'applied', title: 'Применено' },
] as const

type GroupId = (typeof GROUPS)[number]['id']

function groupOf(item: FeedReviewItem): GroupId {
  if (item.state === 'skipped') return 'skipped'
  if (item.state === 'error') return 'errors'
  if (item.state === 'waiting') return 'pending'
  const pending = item.actions.filter((a) => a.status === 'pending')
  const priority = pending.find((a) => a.kind === 'priority')
  if (pending.some((a) => a.kind === 'hide')) return 'hide'
  if (pending.some((a) => a.kind === 'delete')) return 'delete'
  if (priority) {
    const value = Number(priority.payload.priority)
    return value === 5 ? 'high' : value === 3 ? 'medium' : 'low'
  }
  if (pending.some((a) => a.kind === 'metadata')) return 'metadata'
  if (pending.some((a) => a.kind === 'note')) return 'notes'
  if (pending.length) return 'pending'
  if (item.actions.some((a) => a.status === 'applied')) return 'applied'
  return 'notes'
}



export function FeedReviewPanel({ runId }: { runId: number }) {
  const items = useFeedReviewItems(runId)
  const run = useFeedReview(runId, 0)
  const apply = useApplyFeedReview(runId)
  const reject = useRejectFeedReview(runId)
  const finish = useFinishFeedReview(runId)
  const [selected, setSelected] = useState<number[]>([])
  const [opened, setOpened] = useState<Record<string, string | null>>({})

  if (items.data === undefined) return <QueryStatus query={items} />
  if (!items.data.length) return <Text size="sm" c="dimmed">Нечего разбирать</Text>
  const settings = run.data?.settings
  const grouped = GROUPS.map((group) => ({
    ...group,
    items: items.data.filter((item) => groupOf(item) === group.id),
  })).filter((group) => group.items.length)

  const toggle = (id: number) =>
    setSelected((current) =>
      current.includes(id) ? current.filter((x) => x !== id) : [...current, id],
    )
  const runBatch = (kind: 'apply' | 'reject') => {
    if (!selected.length) return
    const mutation = kind === 'apply' ? apply : reject
    mutation.mutate(
      { action_ids: selected },
      {
        onSuccess: () => {
          setSelected([])
          notifications.show({
            message: kind === 'apply' ? 'Действия применены' : 'Действия отклонены',
          })
        },
        onError: (error) => notifications.show({ color: 'red', message: String(error) }),
      },
    )
  }

  return (
    <Stack gap="sm">
      {run.data?.error && <Alert color="red">{run.data.error}</Alert>}
      {grouped.map((group) => (
        <Stack key={group.id} gap={4}>
          <Title order={6}>{group.title} · {group.items.length}</Title>
          <ItemAccordion
            items={group.items}
            keyOf={(item) => String(item.id)}
            value={opened[group.id] ?? null}
            onChange={(value) => setOpened((current) => ({ ...current, [group.id]: value }))}
            leading={(item) => (
              <Checkbox
                size="xs"
                checked={selected.some((id) =>
                  item.actions.some((a) => a.id === id),
                )}
                onChange={() => {
                  const ids = item.actions
                    .filter((a) => a.status === 'pending')
                    .map((a) => a.id)
                  if (!ids.length) return
                  const all = ids.every((id) => selected.includes(id))
                  setSelected((current) =>
                    all
                      ? current.filter((id) => !ids.includes(id))
                      : [...new Set([...current, ...ids])],
                  )
                }}
              />
            )}
            title={(item) => item.snapshot.title}
            summary={(item) =>
              [
                item.snapshot.company,
                item.snapshot.source_name,
                item.snapshot.platform,
                item.error ? `ошибка: ${item.error}` : '',
              ]
                .filter(Boolean)
                .join(' · ')
            }
            actions={() => null}
          >
            {(item) => (
              <ItemDetails
                runId={runId}
                item={item}
                noTailorPlatforms={settings?.no_tailor_platforms ?? []}
                selected={selected}
                onToggle={toggle}
              />
            )}
          </ItemAccordion>
        </Stack>
      ))}
      <Group>
        <Button
          size="xs"
          disabled={!selected.length}
          loading={apply.isPending}
          onClick={() => runBatch('apply')}
        >
          Применить выбранные
        </Button>
        <Button
          size="xs"
          variant="default"
          disabled={!selected.length}
          loading={reject.isPending}
          onClick={() => runBatch('reject')}
        >
          Отклонить выбранные
        </Button>
        <Button
          size="xs"
          variant="subtle"
          loading={finish.isPending}
          onClick={() => finish.mutate(undefined, {
            onSuccess: () => notifications.show({ message: 'Разбор завершён' }),
          })}
        >
          Завершить разбор
        </Button>
      </Group>
    </Stack>
  )
}

function ItemDetails({
  runId,
  item,
  noTailorPlatforms,
  selected,
  onToggle,
}: {
  runId: number
  item: FeedReviewItem
  noTailorPlatforms: string[]
  selected: number[]
  onToggle: (id: number) => void
}) {
  const action = useFeedReviewItemAction(runId)
  const undo = useUndoFeedReviewAction(runId)
  const variants = useCvVariants()
  const [note, setNote] = useState(
    String(item.decision?.note ?? item.triage?.note ?? ''),
  )
  const [reasons, setReasons] = useState<string[]>(
    (item.decision?.hide_reasons as string[] | undefined) ??
      (item.triage?.reason ? [String(item.triage.reason)] : []),
  )
  useEffect(() => {
    setNote(String(item.decision?.note ?? item.triage?.note ?? ''))
  }, [item.id, item.decision, item.triage])
  const target = item.snapshot.target
  const platform = target?.platform ?? item.snapshot.platform
  const tailorBlocked = noTailorPlatforms.includes(platform)
  const mutate = (body: unknown, onSuccess?: () => void) =>
    action.mutate(
      { itemId: item.id, action: 'patch', body },
      {
        onSuccess: () => {
          onSuccess?.()
          notifications.show({ message: 'Сохранено' })
        },
        onError: (error) => notifications.show({ color: 'red', message: String(error) }),
      },
    )
  const pending = item.actions.filter((a) => a.status === 'pending')
  return (
    <Stack gap="xs" pt="xs">
      <Group gap="xs" wrap="nowrap">
        <TextInput
          size="xs"
          style={{ flex: 1 }}
          label="Заметка"
          value={note}
          onChange={(e) => setNote(e.currentTarget.value)}
          onBlur={() => note !== String(item.decision?.note ?? '') && mutate({ note })}
        />
        <Select
          size="xs"
          w={110}
          label="Приоритет"
          clearable
          value={item.decision?.priority ? String(item.decision.priority) : null}
          data={[
            { value: '5', label: '5' },
            { value: '3', label: '3' },
            { value: '1', label: '1' },
          ]}
          onChange={(value) => value && mutate({ priority: Number(value), note })}
        />
      </Group>
      {reasons.length > 0 && (
        <MultiSelect
          size="xs"
          label="Причины скрытия"
          data={HIDE_REASONS.map(({ key, label }) => ({ value: key, label }))}
          value={reasons}
          onChange={(value) => {
            setReasons(value)
            mutate({ hide_reasons: value as HideReason[], note })
          }}
        />
      )}
      <Group gap="xs" wrap="nowrap">
        <Select
          size="xs"
          label="Цель отклика"
          style={{ flex: 1 }}
          value={item.target_vacancy_id ? String(item.target_vacancy_id) : null}
          data={item.snapshot.members.map((member) => ({
            value: String(member.id),
            label: `${member.title} · ${member.source_name}`,
          }))}
          onChange={(value) =>
            value && mutate({ target_vacancy_id: Number(value) })
          }
        />
        <Select
          size="xs"
          label="Основное резюме"
          style={{ flex: 1 }}
          value={item.cv_variant_id ? String(item.cv_variant_id) : '0'}
          data={[
            { value: '0', label: 'Профиль' },
            ...(variants.data ?? []).map((variant) => ({
              value: String(variant.id),
              label: variant.vacancy?.id === item.target_vacancy_id
                ? `${variant.name} · по вакансии`
                : variant.name,
            })),
          ]}
          onChange={(value) =>
            mutate({ cv_variant_id: value && value !== '0' ? Number(value) : null })
          }
        />
      </Group>
      {item.snapshot.target && (
        <Text size="xs" c="dimmed">
          Цель: {item.snapshot.target.title} · {item.snapshot.target.source_name} ·{' '}
          причина: {item.snapshot.target.reason}
          {item.snapshot.target.contacts.length > 0 &&
            ` · контакты: ${item.snapshot.target.contacts.join(', ')}`}
        </Text>
      )}
      <Group gap="xs">
        <Button
          size="xs"
          variant="light"
          disabled={tailorBlocked || action.isPending}
          title={tailorBlocked ? 'Для этой платформы адаптация недоступна' : undefined}
          onClick={() => action.mutate({ itemId: item.id, action: 'tailor' })}
        >
          Адаптировать
        </Button>
        <Button
          size="xs"
          variant="light"
          loading={action.isPending}
          onClick={() => action.mutate({ itemId: item.id, action: 'letter' })}
        >
          Написать письмо
        </Button>
        <Button
          size="xs"
          variant="subtle"
          loading={action.isPending}
          onClick={() => action.mutate({ itemId: item.id, action: 'metadata' })}
        >
          Дозаполнить
        </Button>
        {item.target_vacancy_id && (
          <Button
            size="xs"
            variant="subtle"
            component={Link}
            to={`/vacancies/${item.target_vacancy_id}?apply=1`}
          >
            Открыть отклик
          </Button>
        )}
        {item.state === 'error' && (
          <Button
            size="xs"
            variant="light"
            color="red"
            onClick={() => action.mutate({ itemId: item.id, action: 'retry' })}
          >
            Повторить
          </Button>
        )}
        {item.state === 'waiting' && (
          <>
            <Button
              size="xs"
              variant="subtle"
              onClick={() => action.mutate({ itemId: item.id, action: 'continue', body: { without_adaptation: true } })}
            >
              Продолжить без адаптации
            </Button>
            <Button
              size="xs"
              variant="subtle"
              color="gray"
              onClick={() => action.mutate({ itemId: item.id, action: 'skip' })}
            >
              Пропустить
            </Button>
          </>
        )}
      </Group>
      {item.adaptation_id && item.cv_variant_id && (
        <Anchor
          size="sm"
          component={Link}
          to={`/cv/${item.cv_variant_id}/tailor?adaptation=${item.adaptation_id}`}
        >
          Открыть адаптацию
        </Anchor>
      )}
      {item.generation_id && (
        <Anchor size="sm" component={Link} to="/generations">
          Открыть письмо
        </Anchor>
      )}
      {pending.some((a) => a.kind === 'metadata') && (
        <MetadataTable actions={pending.filter((a) => a.kind === 'metadata')} />
      )}
      <Stack gap={4}>
        {item.actions.map((entry) => (
          <ActionRow
            key={entry.id}
            action={entry}
            checked={selected.includes(entry.id)}
            onToggle={() => onToggle(entry.id)}
            onUndo={
              entry.status === 'applied' && entry.kind !== 'delete'
                ? () => undo.mutate(entry.id)
                : undefined
            }
          />
        ))}
      </Stack>
    </Stack>
  )
}

function ActionRow({
  action,
  checked,
  onToggle,
  onUndo,
}: {
  action: FeedReviewAction
  checked: boolean
  onToggle: () => void
  onUndo?: () => void
}) {
  return (
    <Group gap="xs" wrap="nowrap">
      {action.status === 'pending' && (
        <Checkbox size="xs" checked={checked} onChange={onToggle} />
      )}
      <Badge size="sm" variant="light">
        {action.kind}
      </Badge>
      <Text size="xs" c={action.status === 'failed' || action.status === 'stale' ? 'red' : 'dimmed'}>
        {action.status}
        {action.auto ? ' · автоматически' : ''}
        {action.error ? ` · ${action.error}` : ''}
      </Text>
      {onUndo && (
        <Button size="compact-xs" variant="subtle" onClick={onUndo}>
          Отменить
        </Button>
      )}
    </Group>
  )
}

function MetadataTable({ actions }: { actions: FeedReviewAction[] }) {
  const values = Object.assign(
    {},
    ...actions.map((a) => (a.payload.values as Record<string, unknown> | undefined) ?? {}),
  )
  const reasons = Object.assign(
    {},
    ...actions.map((a) => (a.payload.reasons as Record<string, string> | undefined) ?? {}),
  )
  const before = Object.assign(
    {},
    ...actions.map((a) => (a.before?.metadata as Record<string, unknown> | undefined) ?? {}),
  )
  return (
    <Table.ScrollContainer minWidth={480}>
      <Table fz="xs">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Поле</Table.Th>
            <Table.Th>Было</Table.Th>
            <Table.Th>Стало</Table.Th>
            <Table.Th>Причина</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {Object.entries(values).map(([field, value]) => (
            <Table.Tr key={field}>
              <Table.Td>{field}</Table.Td>
              <Table.Td>{String(before[field] ?? '—')}</Table.Td>
              <Table.Td>{String(value)}</Table.Td>
              <Table.Td>{reasons[field] ?? '—'}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  )
}
