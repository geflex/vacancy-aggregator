// The palette of the review screen's action checkboxes (spec 054 §4.4). Only the checkboxes are
// coloured; buttons and chips stay neutral.

export type ReviewCheckKind =
  | 'delete'
  | 'hide'
  | 'priority'
  | 'high'
  | 'medium'
  | 'low'
  | 'metadata'
  | 'note'
  | 'error'
  | 'skipped'

export interface CheckLook {
  color?: string
  styles?: {
    input?: Record<string, string>
    icon?: Record<string, string>
  }
}

export function checkLook(kind: ReviewCheckKind, priority?: number | null): CheckLook {
  const value = kind === 'priority' ? priority : kind === 'high' ? 5 : kind === 'medium' ? 3 : kind === 'low' ? 1 : null
  if (kind === 'delete' || kind === 'error') return { color: 'red' }
  if (kind === 'skipped' || kind === 'note') return { color: 'gray' }
  if (kind === 'metadata') return { color: 'violet' }
  if (kind === 'low' || value === 1) return { color: 'blue' }
  if (kind === 'hide') {
    return {
      styles: {
        input: {
          backgroundColor: 'var(--mantine-color-text)',
          borderColor: 'var(--mantine-color-text)',
        },
        icon: { color: 'var(--mantine-color-body)' },
      },
    }
  }
  if (value === 5) {
    return {
      styles: {
        input: {
          backgroundColor: 'var(--mantine-color-red-1)',
          borderColor: 'var(--mantine-color-red-7)',
        },
        icon: { color: 'var(--mantine-color-body)' },
      },
    }
  }
  if (value === 3) {
    return {
      styles: {
        input: {
          backgroundColor: 'var(--mantine-color-yellow-4)',
          borderColor: 'var(--mantine-color-yellow-6)',
        },
        icon: { color: 'var(--mantine-color-white)' },
      },
    }
  }
  return { color: 'blue' }
}

export function decisionLook(kind: string): CheckLook {
  if (kind === 'delete') return checkLook('delete')
  if (kind === 'hide') return checkLook('hide')
  if (kind === 'high') return checkLook('high')
  if (kind === 'medium') return checkLook('medium')
  if (kind === 'low') return checkLook('low')
  if (kind === 'metadata') return checkLook('metadata')
  if (kind === 'note') return checkLook('note')
  return {}
}
