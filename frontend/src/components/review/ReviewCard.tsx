import {
  ActionIcon,
  Anchor,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Select,
  Stack,
  Table,
  Text,
  Textarea,
  Tooltip,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import {
  IconAlertTriangle,
  IconChevronDown,
  IconNote,
  IconRefresh,
} from '@tabler/icons-react'
import { useState } from 'react'
import { Link } from 'react-router'

import {
  useCvVariants,
  useFeedReviewItemAction,
  useReviewApply,
  useReviewPatch,
  useReviewReject,
  useReviewRestore,
  useToday,
  useUndoReviewActions,
} from '../../api/hooks'
import type {
  FeedReviewAction,
  HideReason,
  ReviewApplyResult,
  ReviewItem,
} from '../../api/types'
import { reasonLabel } from '../../lib/hideReasons'
import { PLATFORM_LABELS, formatSalary } from '../../lib/format'
import { formatPlaces, usePlaceIndex } from '../../lib/places'
import { publicationHint, publicationRange } from '../../lib/publication'
import { checkLook } from '../../lib/reviewColors'
import { MatchBadge } from '../MatchBadge'
import { GroupBadge, MetaBadges } from '../VacancyCard'
import { ACTION_LABELS, confirmActions } from './dialogs'

const STATE: Record<string, { label: string; color: string }> = {
  awaiting: { label: 'ждёт решения', color: 'blue' },
  pause: { label: 'пауза', color: 'yellow' },
  applied: { label: 'применено', color: 'green' },
  rejected: { label: 'отклонено', color: 'gray' },
  error: { label: 'ошибка', color: 'red' },
  skipped: { label: 'пропущено', color: 'gray' },
}

const REASON_LABELS: Record<string, string> = {
  hh: 'hh-оригинал',
  contacts: 'есть контакты',
  canonical: 'основная вакансия',
  manual: 'выбрана вручную',
}

function statusBadge(item: ReviewItem) {
  const info = STATE[item.outcome] ?? STATE.awaiting
  return (
    <Badge size="sm" variant="light" color={info.color} style={{ flexShrink: 0 }}>
      {info.label}
    </Badge>
  )
}

function noteOf(item: ReviewItem): string {
  const pending = item.actions.filter((a) => a.kind === 'note')
  const fromAction = pending.find((a) => a.payload.note)?.payload.note
  if (typeof fromAction === 'string') return fromAction
  const decision = item.decision ?? {}
  return typeof decision.note === 'string' ? decision.note : ''
}

function confidenceOf(item: ReviewItem): number | null {
  const decision = item.decision ?? {}
  if (typeof decision.confidence === 'number') return decision.confidence
  const triage = item.triage ?? {}
  return typeof triage.confidence === 'number' ? triage.confidence : null
}

function priorityOf(action: FeedReviewAction): number | null {
  const value = Number(action.payload.priority)
  return value === 5 || value === 3 || value === 1 ? value : null
}

function actionLabel(action: FeedReviewAction): string {
  if (action.kind === 'metadata') {
    const count = Object.keys((action.payload.values as Record<string, unknown>) ?? {}).length
    return `Метаданные · ${count} поля`
  }
  return ACTION_LABELS[action.kind] ?? action.kind
}

export function ReviewCard({
  item,
  onRun,
  unchecked,
  onToggle,
  onToggleAll,
}: {
  item: ReviewItem
  onRun: (runId: number) => void
  unchecked: Set<number>
  onToggle: (actionId: number) => void
  onToggleAll: (actionIds: number[], checked: boolean) => void
}) {
  const vacancy = item.vacancy
  const snapshot = item.snapshot
  const today = useToday().data
  const places = usePlaceIndex()
  const patch = useReviewPatch()
  const apply = useReviewApply()
  const reject = useReviewReject()
  const restore = useReviewRestore()
  const undo = useUndoReviewActions()
  const itemAction = useFeedReviewItemAction(item.run.id)
  const variants = useCvVariants()
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState(false)
  const [note, setNote] = useState(noteOf(item))

  const noteText = noteOf(item)
  const pending = item.actions.filter((a) => a.status === 'pending')
  const applied = item.actions.filter((a) => a.status === 'applied')
  const rejected = item.actions.filter((a) => a.status === 'rejected')
  const checked = pending.filter((a) => !unchecked.has(a.id))
  const allChecked = pending.length > 0 && checked.length === pending.length
  const someChecked = checked.length > 0 && !allChecked
  const done = ['applied', 'rejected', 'skipped'].includes(item.outcome)
  const title = vacancy?.title ?? snapshot.title
  const company = vacancy?.company ?? snapshot.company
  const metadata = vacancy?.metadata ?? snapshot.metadata
  const origins = vacancy?.metadata_origins ?? snapshot.metadata_origins
  const salary = formatSalary(metadata)
  const location = formatPlaces(metadata.place, metadata.location, places)
  const confidence = confidenceOf(item)
  const decision = item.decision ?? {}
  const triage = item.triage ?? {}
  const hideReasons = Array.isArray(decision.hide_reasons)
    ? (decision.hide_reasons as string[])
    : triage.reason
      ? [String(triage.reason)]
      : []
  const metadataActions = pending.filter((a) => a.kind === 'metadata')
  const snapshotMembers = snapshot.members?.length ?? 0
  const changed =
    vacancy !== null && vacancy.group_size > snapshotMembers && snapshotMembers > 0
  const targetId = item.target_vacancy_id ?? vacancy?.id ?? null
  const targetPlatform = snapshot.target?.platform ?? vacancy?.platform ?? ''
  const pause = item.outcome === 'pause'

  const fail = (error: unknown) =>
    notifications.show({ color: 'red', message: String(error) })
  const save = (body: Record<string, unknown>) =>
    patch.mutate({ itemId: item.id, body }, { onError: fail })

  const toggleAll = (value: boolean) =>
    onToggleAll(
      pending.map((a) => a.id),
      value,
    )

  const showApplied = (results: ReviewApplyResult[]) => {
    const appliedResults = results.filter((r) => r.status === 'applied')
    const bad = results.filter((r) => r.status === 'stale' || r.status === 'failed')
    if (bad.length) {
      notifications.show({
        color: 'red',
        title: 'Не все действия применены',
        message: bad.map((r) => r.error ?? r.status).join('; '),
      })
    }
    if (!appliedResults.length) return
    const entries = appliedResults
      .filter((r) => checked.find((a) => a.id === r.action_id)?.kind !== 'delete')
      .map((r) => ({ run_id: item.run.id, action_id: r.action_id }))
    notifications.show({
      message: (
        <Group gap="xs" wrap="nowrap">
          <Text size="sm">Применено действий: {appliedResults.length}</Text>
          {entries.length > 0 && (
            <Button
              size="compact-xs"
              variant="subtle"
              onClick={() => undo.mutate(entries, { onError: fail })}
            >
              Отменить
            </Button>
          )}
        </Group>
      ),
      autoClose: 10000,
    })
  }

  const runApply = (exclude: boolean) => {
    const ids = checked.map((a) => a.id)
    if (!ids.length) return
    apply.mutate(
      { action_ids: ids, exclude },
      {
        onSuccess: (data) => showApplied(data.results),
        onError: fail,
      },
    )
  }

  const applyChecked = () => {
    if (pause) return
    const composition: Record<string, number> = {}
    for (const action of checked) {
      composition[action.kind] = (composition[action.kind] ?? 0) + 1
    }
    if (!checked.length) return
    if (composition.delete) {
      confirmActions({ composition, danger: true, onConfirm: runApply })
    } else {
      runApply(true)
    }
  }

  const rejectAll = () => {
    if (!pending.length) return
    reject.mutate(
      { action_ids: pending.map((a) => a.id) },
      {
        onSuccess: () => notifications.show({ message: 'Отклонено предложений: ' + pending.length }),
        onError: fail,
      },
    )
  }

  return (
    <Card withBorder padding="md" opacity={done ? 0.6 : 1}>
      <Stack gap={6}>
        <Group justify="space-between" wrap="nowrap" align="start">
          <Group gap="xs" wrap="nowrap" align="center" style={{ minWidth: 0 }}>
            <MatchBadge match={vacancy?.match ?? null} compact />
            <Tooltip multiline maw={560} label={title}>
              <Anchor
                component={Link}
                to={targetId ? `/vacancies/${targetId}` : '/'}
                fw={600}
                lineClamp={2}
              >
                {title}
              </Anchor>
            </Tooltip>
          </Group>
          <Group gap={6} wrap="nowrap" align="center">
            <Tooltip label="Показать только этот разбор">
              <Anchor
                size="xs"
                c="dimmed"
                style={{ whiteSpace: 'nowrap' }}
                onClick={() => onRun(item.run.id)}
              >
                разбор {item.run.title.replace(/^Разбор ленты — /, '')}
              </Anchor>
            </Tooltip>
            {!done && item.outcome !== 'error' && pending.length > 0 && (
              <Tooltip label="Отметить все действия карточки">
                <Checkbox
                  size="xs"
                  className="va-review-check"
                  checked={allChecked}
                  indeterminate={someChecked}
                  onChange={(e) => toggleAll(e.currentTarget.checked)}
                />
              </Tooltip>
            )}
            {statusBadge(item)}
            <ActionIcon
              size="sm"
              variant="subtle"
              color="gray"
              onClick={() => setOpen((value) => !value)}
              aria-label="Подробнее"
            >
              <IconChevronDown
                size={16}
                style={{ transform: open ? 'rotate(180deg)' : undefined }}
              />
            </ActionIcon>
          </Group>
        </Group>

        <Group gap="xs" wrap="wrap">
          {company && <Text size="sm" fw={500}>{company}</Text>}
          {salary && <Text size="sm" c="green.7" fw={600}>{salary}</Text>}
          {location && <Text size="sm" c="dimmed">{location}</Text>}
          {vacancy && (
            <Tooltip label={`Лента источника «${vacancy.source_name}»`}>
              <Badge
                variant="outline"
                size="sm"
                component={Link}
                to={`/feed/${vacancy.source_id}`}
                style={{ cursor: 'pointer' }}
              >
                {vacancy.platform === 'telegram'
                  ? vacancy.source_name
                  : PLATFORM_LABELS[vacancy.platform] ?? vacancy.source_name}
              </Badge>
            </Tooltip>
          )}
          {vacancy && vacancy.group_size > 1 && <GroupBadge v={vacancy} />}
          <MetaBadges md={metadata} origins={origins} />
          {vacancy && (
            <Tooltip
              multiline
              maw={360}
              label={
                <Text size="sm" style={{ whiteSpace: 'pre-line' }}>
                  {publicationHint(vacancy.first_publication, vacancy.last_publication)}
                </Text>
              }
            >
              <Text size="xs" c="dimmed" ml="auto">
                {publicationRange(vacancy.first_publication.at, vacancy.last_publication.at, today)}
              </Text>
            </Tooltip>
          )}
        </Group>

        {changed && (
          <Group gap={6} wrap="nowrap" c="orange.8">
            <IconAlertTriangle size={14} />
            <Text size="xs">
              В группу добавилась вакансия — состав позиции изменился после разбора
            </Text>
          </Group>
        )}

        {noteText && (
          <Group gap={6} wrap="nowrap" align="flex-start">
            <Tooltip
              label={
                confidence === null
                  ? 'Заметка из разбора'
                  : `Заметка из разбора · уверенность модели в решении ${Number(confidence.toFixed(2))}`
              }
            >
              <IconNote size={14} style={{ color: 'var(--mantine-color-dimmed)', flexShrink: 0, marginTop: 3 }} />
            </Tooltip>
            {editing ? (
              <Textarea
                size="xs"
                autosize
                minRows={1}
                maxRows={5}
                style={{ flex: 1 }}
                value={note}
                autoFocus
                onChange={(e) => setNote(e.currentTarget.value)}
                onBlur={() => {
                  setEditing(false)
                  if (note !== noteText) save({ note })
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') {
                    setNote(noteText)
                    setEditing(false)
                  }
                }}
              />
            ) : (
              <Text
                size="sm"
                c="dimmed"
                lineClamp={2}
                style={{ cursor: 'text', flex: 1 }}
                onClick={() => setEditing(true)}
              >
                {noteText}
              </Text>
            )}
          </Group>
        )}

        {item.outcome === 'error' ? (
          <Group gap="xs">
            <Text size="sm" c="red" style={{ flex: 1 }}>
              Ошибка модели: {item.error ?? 'не удалось разобрать ответ'}
            </Text>
            <Button
              size="xs"
              variant="light"
              leftSection={<IconRefresh size={14} />}
              loading={itemAction.isPending}
              onClick={() =>
                itemAction.mutate(
                  { itemId: item.id, action: 'retry' },
                  { onError: fail },
                )
              }
            >
              Повторить
            </Button>
            <Button
              size="xs"
              variant="subtle"
              onClick={() => itemAction.mutate({ itemId: item.id, action: 'skip' })}
            >
              Пропустить
            </Button>
          </Group>
        ) : done ? (
          <Group gap="xs">
            <Text size="xs" c="dimmed" style={{ flex: 1 }}>
              {applied.length > 0 &&
                `Применено: ${applied.map(actionLabel).join(' · ')}`}
              {rejected.length > 0 && applied.length === 0 &&
                `Отклонено: ${rejected.map(actionLabel).join(' · ')}`}
              {item.outcome === 'skipped' &&
                (snapshot.skip_reason
                  ? `Пропущено: ${String(snapshot.skip_reason)}`
                  : 'Пропущено')}
            </Text>
            {applied.some((a) => a.kind !== 'delete') && (
              <Button
                size="xs"
                variant="subtle"
                onClick={() =>
                  undo.mutate(
                    applied
                      .filter((a) => a.kind !== 'delete')
                      .map((a) => ({ run_id: item.run.id, action_id: a.id })),
                    { onError: fail },
                  )
                }
              >
                Отменить
              </Button>
            )}
            {item.outcome !== 'applied' && (
              <Button
                size="xs"
                variant="subtle"
                loading={restore.isPending}
                onClick={() => restore.mutate(item.id, { onError: fail })}
              >
                Вернуть в ожидающие
              </Button>
            )}
          </Group>
        ) : (
          <>
            <Group gap="xs" wrap="wrap">
              {pending.map((action) => {
                const look = checkLook(
                  action.kind === 'note_skipped' ? 'note' : action.kind,
                  priorityOf(action),
                )
                return (
                  <Group
                    key={action.id}
                    gap={6}
                    wrap="nowrap"
                    px={10}
                    h={30}
                    onClick={() => onToggle(action.id)}
                    style={{
                      border: '1px solid var(--mantine-color-default-border)',
                      borderRadius: 999,
                      cursor: 'pointer',
                    }}
                  >
                    <Checkbox
                      size="xs"
                      className="va-review-check"
                      checked={!unchecked.has(action.id)}
                      onChange={() => onToggle(action.id)}
                      onClick={(event) => event.stopPropagation()}
                      styles={look.styles}
                    />
                    <Text size="xs">{actionLabel(action)}</Text>
                    {action.kind === 'priority' && (
                      <span
                        onClick={(event) => event.stopPropagation()}
                        style={{ display: 'flex' }}
                      >
                        <Select
                          size="xs"
                          w={96}
                          variant="unstyled"
                          value={String(priorityOf(action) ?? '')}
                          styles={{ input: { height: 24, minHeight: 24, paddingInline: 0 } }}
                          data={[
                            { value: '5', label: 'высокий' },
                            { value: '3', label: 'средний' },
                            { value: '1', label: 'низкий' },
                          ]}
                          onChange={(value) => value && save({ priority: Number(value) })}
                        />
                      </span>
                    )}
                  </Group>
                )
              })}
              {pending.length === 0 && (
                <Text size="xs" c="dimmed">
                  Ничего не предлагается · «Пропустить» закрывает позицию
                </Text>
              )}
              <Group gap="xs" ml="auto">
                {pending.length === 0 ? (
                  <Button
                    size="xs"
                    variant="subtle"
                    onClick={() => itemAction.mutate({ itemId: item.id, action: 'skip' })}
                  >
                    Пропустить
                  </Button>
                ) : (
                  <>
                    <Button
                      size="xs"
                      disabled={pause || !checked.length}
                      loading={apply.isPending}
                      onClick={applyChecked}
                    >
                      Применить
                    </Button>
                    <Button
                      size="xs"
                      variant="subtle"
                      color="gray"
                      disabled={pause}
                      loading={reject.isPending}
                      onClick={rejectAll}
                    >
                      Отклонить
                    </Button>
                  </>
                )}
              </Group>
            </Group>
            {pause && (
              <Group gap="xs" wrap="nowrap">
                <Text size="xs" c="yellow.8">
                  Ждёт применения адаптации резюме
                </Text>
                {item.cv_variant_id && item.adaptation_id && (
                  <Anchor
                    size="xs"
                    component={Link}
                    to={`/cv/${item.cv_variant_id}/tailor?adaptation=${item.adaptation_id}`}
                  >
                    Открыть адаптацию
                  </Anchor>
                )}
                <Group gap="xs" ml="auto">
                  <Button
                    size="xs"
                    variant="subtle"
                    onClick={() =>
                      itemAction.mutate({
                        itemId: item.id,
                        action: 'continue',
                        body: { without_adaptation: true },
                      })
                    }
                  >
                    Продолжить без адаптации
                  </Button>
                  <Button
                    size="xs"
                    variant="subtle"
                    color="gray"
                    onClick={() => itemAction.mutate({ itemId: item.id, action: 'skip' })}
                  >
                    Пропустить
                  </Button>
                </Group>
              </Group>
            )}
          </>
        )}

        {open && (
          <Stack gap="xs" pt="xs" style={{ borderTop: '1px solid var(--mantine-color-default-border)' }}>
            <Text size="xs">
              Цель отклика: <b>{snapshot.target?.title ?? title}</b>
              {targetPlatform && ` · ${PLATFORM_LABELS[targetPlatform] ?? targetPlatform}`}
              {snapshot.target?.reason && ` · причина: ${REASON_LABELS[snapshot.target.reason] ?? snapshot.target.reason}`}
              {snapshot.target?.contacts?.length ? ` · контакты: ${snapshot.target.contacts.join(', ')}` : ''}
            </Text>
            <Group gap="xs" wrap="nowrap" align="end">
              <Select
                size="xs"
                label="Основное резюме"
                searchable
                style={{ flex: 1 }}
                value={item.cv_variant_id ? String(item.cv_variant_id) : '0'}
                data={[
                  { value: '0', label: 'Профиль' },
                  ...(variants.data ?? []).map((variant) => ({
                    value: String(variant.id),
                    label:
                      variant.vacancy?.id === item.target_vacancy_id
                        ? `${variant.name} · по вакансии`
                        : variant.name,
                  })),
                ]}
                onChange={(value) =>
                  save({ cv_variant_id: value && value !== '0' ? Number(value) : null })
                }
              />
              <Select
                size="xs"
                label="Цель отклика"
                style={{ flex: 1 }}
                value={item.target_vacancy_id ? String(item.target_vacancy_id) : null}
                data={(snapshot.members ?? []).map((member) => ({
                  value: String(member.id),
                  label: `${member.title} · ${member.source_name}`,
                }))}
                onChange={(value) => value && save({ target_vacancy_id: Number(value) })}
              />
            </Group>
            <Group gap="xs" wrap="wrap">
              <Button
                size="xs"
                variant="light"
                disabled={!item.tailor_allowed || itemAction.isPending}
                title={item.tailor_allowed ? undefined : 'Для этой платформы адаптация недоступна'}
                onClick={() => itemAction.mutate({ itemId: item.id, action: 'tailor' })}
              >
                Адаптировать резюме
              </Button>
              <Button
                size="xs"
                variant="light"
                loading={itemAction.isPending}
                onClick={() => itemAction.mutate({ itemId: item.id, action: 'letter' })}
              >
                Написать письмо
              </Button>
              <Button
                size="xs"
                variant="subtle"
                loading={itemAction.isPending}
                onClick={() => itemAction.mutate({ itemId: item.id, action: 'metadata' })}
              >
                Дозаполнить
              </Button>
              {targetId && (
                <Button
                  size="xs"
                  variant="subtle"
                  component={Link}
                  to={`/vacancies/${targetId}?apply=1`}
                >
                  Открыть отклик
                </Button>
              )}
              {vacancy && vacancy.compare_with !== null && (
                <Button
                  size="xs"
                  variant="subtle"
                  component={Link}
                  to={`/compare?ids=${vacancy.id},${vacancy.compare_with}`}
                >
                  Сравнить дубли ({vacancy.group_size})
                </Button>
              )}
            </Group>
            {hideReasons.length > 0 && (
              <Text size="xs" c="dimmed">
                Причины скрытия: {hideReasons.map((reason) => reasonLabel(reason as HideReason)).join(', ')}
              </Text>
            )}
            {metadataActions.length > 0 && <MetadataTable actions={metadataActions} />}
          </Stack>
        )}
      </Stack>
    </Card>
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
            <Table.Th>Станет</Table.Th>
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
