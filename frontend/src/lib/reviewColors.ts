// The palette of the review screen's action checkboxes (spec 054 §4.4). Only the checkboxes are
// coloured; buttons and chips stay neutral. A checked box is filled with its colour; an unchecked
// one is only an outline of the same colour (`va-review-check` in index.css drops its background).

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
  styles?: {
    input?: Record<string, string>
    icon?: Record<string, string>
  }
}

const INK = 'var(--mantine-color-text)'
const PAPER = 'var(--mantine-color-body)'
const WHITE = 'var(--mantine-color-white)'
// The feed's red action hover wash: reads as light red in both themes.
const RED_WASH = 'color-mix(in srgb, #fa5252 25%, transparent)'

/** A box filled with `fill` when checked, outlined with `border` in both states. */
function box(fill: string, border = fill, icon = WHITE): CheckLook {
  return {
    styles: {
      input: { '--checkbox-color': fill, borderColor: border },
      icon: { color: icon },
    },
  }
}

export function checkLook(kind: ReviewCheckKind, priority?: number | null): CheckLook {
  const value =
    kind === 'priority' ? priority : kind === 'high' ? 5 : kind === 'medium' ? 3 : kind === 'low' ? 1 : null
  if (kind === 'delete' || kind === 'error') return box('var(--mantine-color-red-filled)')
  if (kind === 'skipped' || kind === 'note') return box('var(--mantine-color-gray-filled)')
  if (kind === 'metadata') return box('var(--mantine-color-violet-filled)')
  if (kind === 'low' || value === 1) return box('var(--mantine-color-blue-filled)')
  if (kind === 'hide') return box(INK, INK, PAPER)
  // High priority: a translucent red wash with a red outline and a tick of the outline's colour.
  if (value === 5) {
    return box(RED_WASH, 'var(--mantine-color-red-7)', 'var(--mantine-color-red-7)')
  }
  if (value === 3) {
    return box('var(--mantine-color-yellow-4)', 'var(--mantine-color-yellow-4)', PAPER)
  }
  return box('var(--mantine-color-blue-filled)')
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
