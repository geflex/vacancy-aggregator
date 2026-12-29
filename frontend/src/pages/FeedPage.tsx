import { Alert, Anchor, Button, Center, Checkbox, Group, Loader, Stack, Text, Title, Tooltip } from '@mantine/core'
import { useIntersection } from '@mantine/hooks'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconEyeOff, IconListSearch, IconPlayerPlay, IconTrash } from '@tabler/icons-react'
import { useMutation } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { ApiError, api } from '../api/client'
import {
  useDedupStatus,
  useFeed,
  useInvalidateVacancies,
  useMarkSeen,
  useRunSources,
  useSources,
  useStartFeedReview,
  useToday,
} from '../api/hooks'
import type { FeedFilters, HideReason } from '../api/types'
import { DeleteHint, DontExclude } from '../components/DontExclude'
import { FiltersPanel } from '../components/FiltersPanel'
import { HideReasonsField } from '../components/HideReasons'
import { HeaderFilterBadges } from '../components/HeaderFilterBadges'
import { PageHeader } from '../components/PageHeader'
import { VacancyCard } from '../components/VacancyCard'
import { feedQuery, useFeedFilters } from '../lib/filters'
import { fromNow, RUN_STATUS } from '../lib/format'

type DeleteCount = { count: number; applications: number }

/** The confirmation of a bulk deletion; `groups`: the counts with "Все вакансии группы" (§5.4). */
function BulkDeleteDialog({
  own,
  groups,
  onConfirm,
}: {
  own: DeleteCount
  groups?: DeleteCount
  onConfirm: (exclude: boolean, wholeGroups: boolean) => void
}) {
  const [keep, setKeep] = useState(false)
  const [wholeGroups, setWholeGroups] = useState(false)
  const { count: n, applications } = wholeGroups && groups ? groups : own
  return (
    <Stack gap="sm">
      <Text size="sm">
        Будет удалено <b>{n}</b> вакансий, подходящих под текущие фильтры. Они попадут в список исключённых и не будут
        собраны повторно. Ручные правки удаляются безвозвратно.
        {applications > 0 && (
          <>
            <br />
            <Text span c="red" fw={600}>У {applications} из них есть отклик</Text> — он удалится вместе с резюме и историей.
          </>
        )}
      </Text>
      <DeleteHint />
      {groups && (
        <Checkbox
          label="Все вакансии группы"
          description="Удалить и остальные вакансии групп дублей, даже если они не подходят под фильтры"
          checked={wholeGroups}
          onChange={(e) => setWholeGroups(e.currentTarget.checked)}
        />
      )}
      <DontExclude onChange={setKeep} />
      <Group justify="flex-end" mt="sm">
        <Button variant="default" onClick={() => modals.closeAll()}>
          Отмена
        </Button>
        <Button
          color="red"
          onClick={() => {
            modals.closeAll()
            onConfirm(!keep, wholeGroups && !!groups)
          }}
        >
          Удалить {n}
        </Button>
      </Group>
    </Stack>
  )
}

function useBulkDelete(filters: FeedFilters) {
  const invalidate = useInvalidateVacancies()
  const count = useMutation({
    mutationFn: (whole_groups: boolean) =>
      api<DeleteCount>('/vacancies/delete', { method: 'POST', json: { filters, dry_run: true, whole_groups } }),
  })
  const remove = useMutation({
    mutationFn: ({ exclude, wholeGroups }: { exclude: boolean; wholeGroups: boolean }) =>
      api<{ count: number }>('/vacancies/delete', {
        method: 'POST',
        json: { filters, dry_run: false, exclude, whole_groups: wholeGroups },
      }),
    onSuccess: (r, { exclude }) => {
      notifications.show({ message: `Удалено вакансий: ${r.count}.${exclude ? ' Они добавлены в список исключённых.' : ''}` })
      invalidate()
    },
  })
  const deduplicated = filters.dedup ?? !filters.source_id
  return async () => {
    const own = await count.mutateAsync(false)
    if (!own.count) {
      notifications.show({ message: 'Под фильтры не попадает ни одной вакансии' })
      return
    }
    const groups = deduplicated ? await count.mutateAsync(true) : undefined
    modals.open({
      title: 'Удалить отфильтрованные вакансии?',
      children: (
        <BulkDeleteDialog
          own={own}
          groups={groups && groups.count > own.count ? groups : undefined}
          onConfirm={(exclude, wholeGroups) => remove.mutate({ exclude, wholeGroups })}
        />
      ),
    })
  }
}

/** «Скрыть отфильтрованные»: hides the positions of the matching vacancies (spec 001 §8.3). */
function useBulkHide(filters: FeedFilters) {
  const invalidate = useInvalidateVacancies()
  const hide = (dry_run: boolean, hide_reasons?: HideReason[]) =>
    api<{ count: number }>('/vacancies/hide', { method: 'POST', json: { filters, dry_run, hide_reasons } })
  const confirm = useMutation({
    mutationFn: (reasons: HideReason[]) => hide(false, reasons),
    onSuccess: (r) => {
      notifications.show({ message: `Скрыто позиций: ${r.count}` })
      invalidate()
    },
  })
  const deduplicated = filters.dedup ?? !filters.source_id
  return async () => {
    const { count } = await hide(true)
    if (!count) {
      notifications.show({ message: 'Под фильтры не попадает ни одной нескрытой вакансии' })
      return
    }
    let reasons: HideReason[] = [] // the dialog's chips (spec 029 §3.2)
    modals.openConfirmModal({
      title: 'Скрыть отфильтрованные вакансии?',
      size: 'lg',
      children: (
        <Stack gap="sm">
          <Text size="sm">
            Будет скрыто <b>{count}</b> позиций, подходящих под текущие фильтры. Вернуть — с фильтром «Видимость: скрыта» и
            «Показать в лентах».
            {!deduplicated && <><br />Позиция скрывается целиком — и в других лентах.</>}
          </Text>
          <BulkReasons onChange={(v) => { reasons = v }} />
        </Stack>
      ),
      labels: { confirm: 'Скрыть', cancel: 'Отмена' },
      onConfirm: () => confirm.mutate(reasons),
    })
  }
}

function BulkReasons({ onChange }: { onChange: (v: HideReason[]) => void }) {
  const [value, setValue] = useState<HideReason[]>([])
  return <HideReasonsField value={value} onChange={(v) => { setValue(v); onChange(v) }} />
}

export function FeedPage() {
  const { sourceId } = useParams()
  const today = useToday()
  // The period by default — the apply deadline back from today (spec 014 §3.2).
  const defaultDays = today.data?.deadline_days
  const [urlFilters, setFilters, activeCount] = useFeedFilters(today.data)
  // Options that change nothing stay in the URL but don't refetch the feed (spec §8.2).
  const filters: FeedFilters = { ...feedQuery(urlFilters, today.data), source_id: sourceId }
  const feed = useFeed(filters, !today.isPending)
  const sources = useSources(Boolean(sourceId))
  const run = useRunSources()
  const markSeen = useMarkSeen()
  const bulkDelete = useBulkDelete(filters)
  const bulkHide = useBulkHide(filters)
  const review = useStartFeedReview()
  const navigate = useNavigate()
  const source = sources.data?.find((s) => s.id === sourceId)
  const startReview = () =>
    review.mutate(
      { filters, sort: urlFilters.sort ?? 'match' },
      {
        onSuccess: (data) => {
          if (data.limited > 0 || data.skipped_pending > 0) {
            notifications.show({
              message: [
                `В прогон вошло ${data.counts.total ?? ''}`,
                data.skipped_pending > 0
                  ? `пропущено: ждут подтверждения ${data.skipped_pending}`
                  : '',
                data.limited > 0 ? `ещё ${data.limited} — следующий запуск продолжит` : '',
              ]
                .filter(Boolean)
                .join('; '),
            })
          }
          navigate(`/chats/${data.thread_id}`)
        },
        onError: (error) => {
          notifications.show({
            color: 'red',
            message:
              error instanceof ApiError
                ? error.message
                : 'Не удалось запустить разбор ленты',
          })
        },
      },
    )

  // "New" badges are relative to the previous visit of this feed (spec §8.1).
  const feedKey = sourceId ? `source:${sourceId}` : 'all'
  const marked = useRef<string | null>(null)
  useEffect(() => {
    if (feed.isSuccess && marked.current !== feedKey) {
      marked.current = feedKey
      markSeen.mutate(feedKey)
    }
  }, [feed.isSuccess, feedKey, markSeen])

  const { ref, entry } = useIntersection({ rootMargin: '400px' })
  useEffect(() => {
    if (entry?.isIntersecting && feed.hasNextPage && !feed.isFetchingNextPage) feed.fetchNextPage()
  }, [entry?.isIntersecting, feed])

  const items = feed.data?.pages.flatMap((p) => p.items) ?? []
  const total = feed.data?.pages[0]?.total
  const pendingGroups = useDedupStatus(sourceId).data?.pending_groups ?? 0
  const status = source && (source.running ? 'running' : source.last_run?.status)
  const title = source ? source.name : 'Все вакансии'

  return (
    <Stack gap="sm" maw={1120}>
      <PageHeader title={title}>
        <Group gap="md" wrap="nowrap">
          <Title order={4} lineClamp={1} maw={280}>{title}</Title>
          <HeaderFilterBadges filters={urlFilters} onChange={setFilters} sourceId={sourceId} />
        </Group>
      </PageHeader>
      <Group justify="space-between">
        <div>
          <Text size="sm" c="dimmed">
            {total != null ? `${total} вакансий` : ' '}
            {!sourceId && ' · дубли показаны одной карточкой'}
            {pendingGroups > 0 && urlFilters.linked !== 'pending' && (
              <>
                {' · '}
                <Anchor size="sm" c="orange.7" onClick={() => setFilters({ ...urlFilters, linked: 'pending' })}>
                  требуют подтверждения: {pendingGroups}
                </Anchor>
                {' · '}
                <Anchor size="sm" c="orange.7" component={Link} to="/compare?queue=1">разобрать по очереди</Anchor>
              </>
            )}
            {source?.last_run && status && (
              <>
                {' '}· последний прогон {fromNow(source.last_run.finished_at ?? source.last_run.requested_at)} —{' '}
                {RUN_STATUS[status].label}
              </>
            )}
          </Text>
        </div>
        <Group gap="xs">
          {sourceId && source?.has_connector && (
            <Button
              size="xs"
              variant="light"
              leftSection={<IconPlayerPlay size={14} />}
              loading={run.isPending || source?.running}
              onClick={() => run.mutate([sourceId])}
            >
              Обновить источник
            </Button>
          )}
          <Tooltip label="Разобрать текущую выдачу в чате; лимит — в «Настройки → Чат»">
            <Button
              size="xs"
              variant="light"
              leftSection={<IconListSearch size={14} />}
              loading={review.isPending}
              onClick={startReview}
            >
              Разобрать
            </Button>
          </Tooltip>
          <Button size="xs" variant="subtle" color="gray" leftSection={<IconEyeOff size={14} />} onClick={bulkHide}>
            Скрыть отфильтрованные
          </Button>
          <Button size="xs" variant="subtle" color="red" leftSection={<IconTrash size={14} />} onClick={bulkDelete}>
            Удалить отфильтрованные
          </Button>
        </Group>
      </Group>

      {source?.last_run?.status === 'failed' && !source.running && (
        <Alert color="red" title="Последний прогон завершился ошибкой">
          {source.last_run.error}
        </Alert>
      )}

      <FiltersPanel filters={urlFilters} onChange={setFilters} activeCount={activeCount} sourceId={sourceId} defaultDays={defaultDays} />

      {feed.isError && <Alert color="red">{feed.error.message}</Alert>}
      {feed.isPending && (
        <Center py="xl">
          <Loader />
        </Center>
      )}
      {feed.isSuccess && items.length === 0 && (
        <Text c="dimmed" ta="center" py="xl">
          Ничего не найдено
        </Text>
      )}
      {items.map((v) => (
        <VacancyCard key={v.id} v={v} rank={{ rank_by: filters.rank_by, rank_document: filters.rank_document }} />
      ))}
      <div ref={ref} />
      {feed.isFetchingNextPage && (
        <Center py="md">
          <Loader size="sm" />
        </Center>
      )}
    </Stack>
  )
}
