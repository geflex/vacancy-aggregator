import { Badge, Box, Group, HoverCard } from '@mantine/core'
import { useLayoutEffect, useRef, useState } from 'react'

import type { FeedFilters } from '../api/types'
import { useBadgeLabels } from '../lib/badgeLabels'
import { filterBadges } from '../lib/filterBadges'
import { type ChangeFilters, FilterChip } from './FilterChip'

const GAP = 6
const SIZE = 'md'
const MAX_WIDTH = 260

function More() {
  return <Badge variant="light" size={SIZE} style={{ cursor: 'default', flexShrink: 0 }} styles={{ label: { textTransform: 'none' } }}>…</Badge>
}

/** The filter badges in the app header, one line; those that don't fit are under «…» (spec 001 §8.2). */
export function HeaderFilterBadges({ filters, onChange, sourceId, defaultDays }: {
  filters: FeedFilters
  onChange: ChangeFilters
  sourceId?: string
  defaultDays?: number
}) {
  const badges = filterBadges(filters, defaultDays, useBadgeLabels(sourceId))
  const box = useRef<HTMLDivElement>(null)
  const probe = useRef<HTMLDivElement>(null)
  const [fit, setFit] = useState(badges.length)
  const content = badges.map((b) => b.label).join('\n')

  useLayoutEffect(() => {
    if (!box.current || !probe.current) return
    const container = box.current
    const items = probe.current
    const measure = () => {
      // The probe holds every badge and «…» last.
      const widths = [...items.children].map((c) => (c as HTMLElement).offsetWidth)
      const more = widths.pop() ?? 0
      const room = container.clientWidth
      if (widths.reduce((sum, w) => sum + w + GAP, -GAP) <= room) {
        setFit(widths.length)
        return
      }
      let used = more
      let n = 0
      while (n < widths.length && used + GAP + widths[n] <= room) used += GAP + widths[n++]
      setFit(n)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(container)
    return () => observer.disconnect()
  }, [content])

  if (!badges.length) return null
  const rest = badges.slice(fit)
  return (
    <Box ref={box} flex={1} miw={0} pos="relative" style={{ overflow: 'hidden' }}>
      <div ref={probe} style={{ position: 'absolute', top: 0, left: 0, display: 'flex', gap: GAP, width: 'max-content', visibility: 'hidden', pointerEvents: 'none' }}>
        {badges.map((b) => <FilterChip key={b.field} badge={b} filters={filters} onChange={onChange} size={SIZE} maw={MAX_WIDTH} />)}
        <More />
      </div>
      <Group gap={GAP} wrap="nowrap">
        {badges.slice(0, fit).map((b) => <FilterChip key={b.field} badge={b} filters={filters} onChange={onChange} size={SIZE} maw={MAX_WIDTH} />)}
        {rest.length > 0 && (
          <HoverCard openDelay={0} closeDelay={200} position="bottom-end" shadow="md">
            <HoverCard.Target><div style={{ display: 'flex' }}><More /></div></HoverCard.Target>
            <HoverCard.Dropdown maw={480}>
              <Group gap={GAP}>
                {rest.map((b) => <FilterChip key={b.field} badge={b} filters={filters} onChange={onChange} size={SIZE} />)}
              </Group>
            </HoverCard.Dropdown>
          </HoverCard>
        )}
      </Group>
    </Box>
  )
}
