import { Button, Tooltip } from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconRefresh } from '@tabler/icons-react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { api } from '../api/client'
import { useInvalidateVacancies } from '../api/hooks'
import type { RunOut } from '../api/types'

const POLL_MS = 2000

/** "Обновить с площадки" (spec §8.3): queues a one-vacancy run and waits for the worker. */
export function RefreshButton({ vacancyId }: { vacancyId: number }) {
  const [runId, setRunId] = useState<number | null>(null)
  const invalidate = useInvalidateVacancies()
  const start = useMutation({
    mutationFn: () => api<RunOut>(`/vacancies/${vacancyId}/refresh`, { method: 'POST' }),
    onSuccess: (run) => setRunId(run.id),
  })
  const run = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api<RunOut>(`/runs/${runId}`),
    enabled: runId !== null,
    refetchInterval: (q) => (q.state.data && !['queued', 'running'].includes(q.state.data.status) ? false : POLL_MS),
  })
  const done = run.data && !['queued', 'running'].includes(run.data.status) ? run.data : null
  useEffect(() => {
    if (!done) return
    if (done.status === 'failed') notifications.show({ color: 'red', title: 'Не удалось обновить', message: done.error ?? '' })
    else notifications.show({ message: done.error ?? 'Вакансия обновлена с площадки' })
    invalidate()
    setRunId(null) // eslint-disable-line react-hooks/set-state-in-effect -- the run is over
  }, [done, invalidate])
  return (
    <Tooltip label="Собрать эту вакансию с площадки заново (ручные правки сохранятся)">
      <Button size="xs" variant="default" leftSection={<IconRefresh size={14} />}
        loading={start.isPending || runId !== null} onClick={() => start.mutate()}>
        Обновить с площадки
      </Button>
    </Tooltip>
  )
}
