import {
  Anchor,
  Button,
  Card,
  Center,
  Group,
  Loader,
  Stack,
  Text,
  Title,
} from '@mantine/core'
import { useIntersection } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import { IconMessages } from '@tabler/icons-react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import {
  useReviewApply,
  useReviewQueue,
  useReviewReject,
  useUndoReviewActions,
} from '../api/hooks'
import type {
  ReviewApplyResult,
  ReviewDecisionFilter,
  ReviewFilter,
  ReviewSort,
  ReviewStatus,
} from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { QueryStatus } from '../components/QueryStatus'
import { ProgressStrip } from '../components/review/ProgressStrip'
import { ReviewCard } from '../components/review/ReviewCard'
import { confirmActions } from '../components/review/dialogs'
import {
  ReviewFilters,
  ReviewSort as ReviewSortControls,
  type ReviewFiltersValue,
} from '../components/review/ReviewFilters'
import { plural } from '../lib/format'

const STATUSES: ReviewStatus[] = ['awaiting', 'applied', 'rejected', 'all']
const DECISIONS: ReviewDecisionFilter[] = [
  'any',
  'delete',
  'hide',
  'high',
  'medium',
  'low',
  'metadata',
  'note',
  'none',
]
const SORTS: ReviewSort[] = ['published', 'last_published', 'first_seen', 'match']

function filtersOf(params: URLSearchParams): ReviewFiltersValue {
  const status = params.get('status') as ReviewStatus | null
  const decision = params.get('decision') as ReviewDecisionFilter | null
  const sort = params.get('sort') as ReviewSort | null
  const run = Number(params.get('run'))
  return {
    status: status && STATUSES.includes(status) ? status : 'awaiting',
    decision: decision && DECISIONS.includes(decision) ? decision : 'any',
    run: Number.isFinite(run) && run > 0 ? run : null,
    sort: sort && SORTS.includes(sort) ? sort : 'published',
    prio: params.get('prio') !== '0',
    order: params.get('order') === 'asc' ? 'asc' : 'desc',
  }
}

export function ReviewPage() {
  const [params, setParams] = useSearchParams()
  const [unchecked, setUnchecked] = useState<Set<number>>(new Set())
  const value = filtersOf(params)
  const filter: ReviewFilter = {
    status: value.status,
    decision: value.decision,
    ...(value.run !== null ? { run_id: value.run } : {}),
  }
  const live = useReviewQueue({
    ...filter,
    sort: value.sort,
    prio: value.prio,
    order: value.order,
    limit: 50,
  })
  const apply = useReviewApply()
  const reject = useReviewReject()
  const undo = useUndoReviewActions()

  const update = (next: Partial<ReviewFiltersValue>) => {
    setParams(
      (current) => {
        const search = new URLSearchParams(current)
        const merged = { ...filtersOf(current), ...next }
        const write = (key: string, value: string | number | null, fallback: string | number) => {
          if (value === null || value === fallback) search.delete(key)
          else search.set(key, String(value))
        }
        write('status', merged.status, 'awaiting')
        write('decision', merged.decision, 'any')
        write('run', merged.run, -1)
        write('sort', merged.sort, 'published')
        write('order', merged.order, 'desc')
        if (merged.prio) search.delete('prio')
        else search.set('prio', '0')
        return search
      },
      { replace: true },
    )
    if (next.status !== undefined || next.decision !== undefined || next.run !== undefined) {
      setUnchecked(new Set())
    }
  }

  const { ref, entry } = useIntersection({ rootMargin: '400px' })
  useEffect(() => {
    if (entry?.isIntersecting && live.hasNextPage && !live.isFetchingNextPage) {
      live.fetchNextPage()
    }
  }, [entry?.isIntersecting, live])

  const items = live.data?.pages.flatMap((page) => page.items) ?? []
  const facets = live.data?.pages[0]?.facets
  const runs = live.data?.pages[0]?.active_runs ?? []
  const done = new Map<number, { kind: string; run: number }>()
  for (const item of items) {
    for (const entry of item.actions) {
      done.set(entry.id, { kind: entry.kind, run: item.run.id })
    }
  }

  if (live.data === undefined) {
    return (
      <Stack gap="sm" maw={1120}>
        <PageHeader title="Разбор">
          <Title order={4}>Разбор</Title>
        </PageHeader>
        <QueryStatus query={live} />
      </Stack>
    )
  }

  const summary = facets?.summary
  const waiting = summary?.awaiting ?? 0
  const composition = (() => {
    const counts: Record<string, number> = { ...(facets?.pending ?? {}) }
    for (const id of unchecked) {
      const kind = done.get(id)?.kind
      if (kind && counts[kind]) counts[kind] -= 1
    }
    return counts
  })()
  const runFacet = value.run !== null ? facets?.runs.find((run) => run.id === value.run) : undefined

  const showResults = (results: ReviewApplyResult[]) => {
    const appliedResults = results.filter((result) => result.status === 'applied')
    const bad = results.filter(
      (result) => result.status === 'stale' || result.status === 'failed',
    )
    if (bad.length) {
      notifications.show({
        color: 'red',
        title: 'Не все действия применены',
        message: bad.map((result) => result.error ?? result.status).join('; '),
      })
    }
    if (!appliedResults.length) return
    const entries = appliedResults
      .filter((result) => done.get(result.action_id)?.kind !== 'delete')
      .map((result) => ({
        run_id: done.get(result.action_id)?.run ?? 0,
        action_id: result.action_id,
      }))
      .filter((entry) => entry.run_id > 0)
    notifications.show({
      message: (
        <Group gap="xs" wrap="nowrap">
          <Text size="sm">Применено действий: {appliedResults.length}</Text>
          {entries.length > 0 && (
            <Button size="compact-xs" variant="subtle" onClick={() => undo.mutate(entries)}>
              Отменить
            </Button>
          )}
        </Group>
      ),
      autoClose: 10000,
    })
  }

  const applyFiltered = (exclude: boolean) =>
    apply.mutate(
      {
        filters: filter,
        excluded_action_ids: [...unchecked],
        exclude,
      },
      {
        onSuccess: (result) => showResults(result.results),
        onError: (error) => notifications.show({ color: 'red', message: String(error) }),
      },
    )

  const applyAll = () => {
    if (!waiting) return
    if ((composition.delete ?? 0) > 0) {
      confirmActions({ composition, danger: true, onConfirm: applyFiltered })
    } else {
      applyFiltered(true)
    }
  }

  const rejectAll = () => {
    if (!waiting) return
    reject.mutate(
      { filters: filter },
      {
        onSuccess: () => notifications.show({ message: 'Отклонено предложений: ' + waiting }),
        onError: (error) => notifications.show({ color: 'red', message: String(error) }),
      },
    )
  }

  return (
    <Stack gap="sm" maw={1120}>
      <PageHeader title="Разбор">
        <Group justify="space-between" wrap="wrap" align="center">
          <Title order={4}>Разбор</Title>
          <Group gap="xs">
            {runFacet && (
              <Button
                size="xs"
                variant="subtle"
                leftSection={<IconMessages size={14} />}
                component={Link}
                to={`/chats/${runFacet.thread_id}`}
              >
                Чат разбора
              </Button>
            )}
            <Button size="xs" disabled={!waiting} loading={apply.isPending} onClick={applyAll}>
              Применить{waiting ? ` (${waiting})` : ''}
            </Button>
            <Button
              size="xs"
              variant="subtle"
              color="gray"
              disabled={!waiting}
              loading={reject.isPending}
              onClick={rejectAll}
            >
              Отклонить{waiting ? ` (${waiting})` : ''}
            </Button>
          </Group>
        </Group>
      </PageHeader>

      {runs.length > 0 && <ProgressStrip runs={runs} />}

      {facets && (
        <Card withBorder padding="sm">
          <Stack gap="xs">
            <ReviewFilters value={value} facets={facets} onChange={update} />
            <Group justify="space-between" align="center" gap="xs" wrap="wrap">
              <Text size="sm" c="dimmed">
                <b>{plural(summary?.total ?? 0, 'позиция', 'позиции', 'позиций')}</b>
                {summary?.awaiting ? ` · ждут решения ${summary.awaiting}` : ''}
                {summary?.applied ? ` · применено ${summary.applied}` : ''}
                {summary?.rejected ? ` · отклонено ${summary.rejected}` : ''}
                {summary?.other ? ` · ошибки и пропуски ${summary.other}` : ''}
              </Text>
              <ReviewSortControls value={value} onChange={update} />
            </Group>
          </Stack>
        </Card>
      )}

      {items.length === 0 && (
        <Stack align="center" py="xl" gap={4}>
          {value.status === 'awaiting' && value.decision === 'any' ? (
            <>
              <Text fw={600}>Ожидающих решений нет</Text>
              <Text size="sm" c="dimmed" ta="center">
                Всё подтверждено или отклонено. Новый разбор запускается в{' '}
                <Anchor component={Link} to="/">
                  ленте
                </Anchor>{' '}
                — так у него есть фильтры и источник.
              </Text>
            </>
          ) : (
            <Text c="dimmed">Ничего не найдено</Text>
          )}
        </Stack>
      )}

      {items.map((item) => (
        <ReviewCard
          key={item.id}
          item={item}
          onRun={(runId) => update({ run: runId })}
          unchecked={unchecked}
          onToggle={(actionId) =>
            setUnchecked((current) => {
              const next = new Set(current)
              if (next.has(actionId)) next.delete(actionId)
              else next.add(actionId)
              return next
            })
          }
          onToggleAll={(actionIds, checked) =>
            setUnchecked((current) => {
              const next = new Set(current)
              for (const id of actionIds) {
                if (checked) next.delete(id)
                else next.add(id)
              }
              return next
            })
          }
        />
      ))}
      <div ref={ref} />
      {live.isFetchingNextPage && (
        <Center py="md">
          <Loader size="sm" />
        </Center>
      )}
    </Stack>
  )
}
