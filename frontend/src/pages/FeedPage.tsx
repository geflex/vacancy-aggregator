import { Alert, Anchor, Button, Center, Group, Loader, Stack, Text } from '@mantine/core'
import { useIntersection } from '@mantine/hooks'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconPlayerPlay, IconTrash } from '@tabler/icons-react'
import { useMutation } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { useParams } from 'react-router'

import { api } from '../api/client'
import { useDedupStatus, useFeed, useInvalidateVacancies, useMarkSeen, useRunSources, useSources } from '../api/hooks'
import type { FeedFilters } from '../api/types'
import { DontExclude } from '../components/DontExclude'
import { FiltersPanel } from '../components/FiltersPanel'
import { PageHeader } from '../components/PageHeader'
import { VacancyCard } from '../components/VacancyCard'
import { useFeedFilters } from '../lib/filters'
import { fromNow, RUN_STATUS } from '../lib/format'

function useBulkDelete(filters: FeedFilters) {
  const invalidate = useInvalidateVacancies()
  const count = useMutation({
    mutationFn: () => api<{ count: number; applications: number }>('/vacancies/delete', { method: 'POST', json: { filters, dry_run: true } }),
  })
  const remove = useMutation({
    mutationFn: (exclude: boolean) =>
      api<{ count: number }>('/vacancies/delete', { method: 'POST', json: { filters, dry_run: false, exclude } }),
    onSuccess: (r, exclude) => {
      notifications.show({ message: `Удалено вакансий: ${r.count}.${exclude ? ' Они добавлены в список исключённых.' : ''}` })
      invalidate()
    },
  })
  return async () => {
    const { count: n, applications } = await count.mutateAsync()
    if (!n) {
      notifications.show({ message: 'Под фильтры не попадает ни одной вакансии' })
      return
    }
    const choice = { keep: false } // the modal content is not reactive: read on confirm
    modals.openConfirmModal({
      title: 'Удалить отфильтрованные вакансии?',
      children: (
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
        <DontExclude onChange={(keep) => (choice.keep = keep)} />
        </Stack>
      ),
      labels: { confirm: `Удалить ${n}`, cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(!choice.keep),
    })
  }
}

export function FeedPage() {
  const { sourceId } = useParams()
  const [urlFilters, setFilters, activeCount] = useFeedFilters()
  const filters: FeedFilters = { ...urlFilters, source_id: sourceId }
  const feed = useFeed(filters)
  const sources = useSources()
  const run = useRunSources()
  const markSeen = useMarkSeen()
  const bulkDelete = useBulkDelete(filters)
  const source = sources.data?.find((s) => s.id === sourceId)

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
  const pendingGroups = useDedupStatus().data?.pending_groups ?? 0
  const status = source && (source.running ? 'running' : source.last_run?.status)

  return (
    <Stack gap="sm" maw={1100}>
      <PageHeader>{source ? source.name : 'Все вакансии'}</PageHeader>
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
          {sourceId && source?.platform !== 'manual' && (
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

      <FiltersPanel filters={urlFilters} onChange={setFilters} activeCount={activeCount} sourceId={sourceId} />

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
        <VacancyCard key={v.id} v={v} />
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
