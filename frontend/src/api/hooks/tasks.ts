// The sidebar's background work (spec 049).

import { useQuery } from '@tanstack/react-query'

import { api } from '../client'
import type { ActiveTasks } from '../types'
import { keys } from './keys'

/** Runs and other tasks for the sidebar indicators; faster while something is going on. */
export function useActiveTasks() {
  return useQuery({
    queryKey: keys.activeTasks,
    queryFn: () => api<ActiveTasks>('/tasks/active'),
    staleTime: 0,
    refetchInterval: (query) => {
      const data = query.state.data
      return data && (data.runs.count > 0 || data.tasks.count > 0) ? 3000 : 15_000
    },
  })
}
