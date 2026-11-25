// The sidebar's background work: runs and other tasks (spec 049).

export type ActiveTaskKind = 'run' | 'notifications' | 'dedup' | 'metadata' | 'cover_letter' | 'analyst' | 'chat' | 'tailor'

export interface TaskProgress {
  done: number
  total: number | null
}

export interface ActiveTask {
  kind: ActiveTaskKind
  title: string
  status: 'running' | 'queued'
  detail: string | null
  progress: TaskProgress | null
  href: string | null
}

export interface ActiveTaskGroup {
  count: number
  items: ActiveTask[]
}

export interface ActiveTasks {
  runs: ActiveTaskGroup
  tasks: ActiveTaskGroup
}
