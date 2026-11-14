import { Alert, Button, Center, Loader, Text } from '@mantine/core'
import type { UseQueryResult } from '@tanstack/react-query'

import { ApiError } from '../api/client'

/** In place of a query's data that hasn't come: a loader while it loads, the error with a retry
 * when it failed. A failed load is never shown as an empty list — «Прогонов нет» while the API
 * is down is a lie. Usage: `if (!q.data) return <QueryStatus query={q} />`. */
export function QueryStatus({ query, size = 'md', py = 'xl', title = 'Не удалось загрузить' }: {
  query: Pick<UseQueryResult<unknown>, 'isError' | 'error' | 'refetch' | 'isFetching'>
  size?: 'xs' | 'sm' | 'md'
  py?: string
  title?: string
}) {
  if (!query.isError) return <Center py={py}><Loader size={size} /></Center>
  return <QueryErrorAlert error={query.error} onRetry={() => query.refetch()} retrying={query.isFetching} title={title} />
}

export function QueryErrorAlert({ error, onRetry, retrying, title = 'Не удалось загрузить' }: {
  error: unknown
  onRetry?: () => void
  retrying?: boolean
  title?: string
}) {
  const errors = error instanceof ApiError ? error.errors : []
  return (
    <Alert color="red" title={title}>
      <Text size="sm">{error instanceof Error ? error.message : String(error)}</Text>
      {errors.map((x) => <Text key={x} size="sm">{x}</Text>)}
      {onRetry && (
        <Button size="xs" mt="xs" variant="white" color="red" loading={retrying} onClick={onRetry}>Повторить</Button>
      )}
    </Alert>
  )
}
