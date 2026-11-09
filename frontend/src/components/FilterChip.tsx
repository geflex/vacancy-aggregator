import { Badge, CloseButton, type MantineSize } from '@mantine/core'

import type { FeedFilters } from '../api/types'
import type { FilterBadge } from '../lib/filterBadges'

export type ChangeFilters = (next: FeedFilters, options?: { push?: boolean }) => void

/** An active filter with a cross that resets it (spec 001 §8.2, B59). */
export function FilterChip({ badge, filters, onChange, size = 'lg', maw = '100%' }: {
  badge: FilterBadge
  filters: FeedFilters
  onChange: ChangeFilters
  size?: MantineSize
  maw?: number | string
}) {
  return (
    <Badge variant="light" size={size} maw={maw} title={badge.label} style={{ flexShrink: 0 }}
      styles={{ label: { textTransform: 'none', fontWeight: 500 } }}
      rightSection={<CloseButton size="xs" variant="transparent" aria-label={`Сбросить: ${badge.label}`}
        onClick={() => onChange(badge.clear(filters), { push: true })} />}>
      {badge.label}
    </Badge>
  )
}
