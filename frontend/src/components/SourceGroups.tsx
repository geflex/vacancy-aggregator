import { DndContext, PointerSensor, pointerWithin, useDraggable, useDroppable, useSensor, useSensors } from '@dnd-kit/core'
import type { DragEndEvent, DragOverEvent } from '@dnd-kit/core'
import { Box, Group, Stack, Text } from '@mantine/core'
import { IconGripVertical } from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'

import { useReorderSources } from '../api/hooks'
import type { SourceOut } from '../api/types'
import { PLATFORM_LABELS } from '../lib/format'

type Indicator = 'top' | 'bottom' | null

/**
 * An item (a source, or a whole platform group) dragged by its handle (spec §8.1, §8.4).
 * `children` places the handle; drops are off for the other kind of item being dragged.
 */
function Sortable({ id, disabled, dropDisabled, indicator, children }: {
  id: string
  disabled: boolean
  dropDisabled: boolean
  indicator: Indicator
  children: (handle: ReactNode) => ReactNode
}) {
  const drag = useDraggable({ id, disabled })
  const drop = useDroppable({ id, disabled: disabled || dropDisabled })
  const line = '2px solid var(--mantine-primary-color-filled)'
  const handle = (
    <Box w={14} style={{ flexShrink: 0, display: 'flex', cursor: disabled ? undefined : 'grab', touchAction: 'none' }}
      className={disabled ? undefined : 'sortable-handle'} {...drag.listeners} {...drag.attributes}>
      {!disabled && <IconGripVertical size={14} color="var(--mantine-color-dimmed)" />}
    </Box>
  )
  return (
    <Box ref={(el: HTMLDivElement | null) => { drag.setNodeRef(el); drop.setNodeRef(el) }}
      style={{
        transform: drag.transform ? `translate3d(0, ${drag.transform.y}px, 0)` : undefined,
        position: 'relative',
        zIndex: drag.isDragging ? 10 : undefined,
        opacity: drag.isDragging ? 0.7 : 1,
        borderTop: indicator === 'top' ? line : '2px solid transparent',
        borderBottom: indicator === 'bottom' ? line : '2px solid transparent',
      }}>
      {children(handle)}
    </Box>
  )
}

function move<T>(list: T[], from: number, to: number): T[] {
  const next = [...list]
  next.splice(to, 0, ...next.splice(from, 1))
  return next
}

function GroupHeader({ platform, first, handle }: { platform: string; first: boolean; handle?: ReactNode }) {
  return (
    <Group gap={0} wrap="nowrap" className="sortable-row" mt={first ? 4 : 'sm'}>
      {handle}
      <Text size="xs" c="dimmed" tt="uppercase" fw={700} px="sm">
        {platform === 'manual' ? 'Вручную' : PLATFORM_LABELS[platform] ?? platform}
      </Text>
    </Group>
  )
}

/**
 * Sources grouped by platform, in the order of settings.yaml (spec §8.1). With `sortable` the order
 * is changed by dragging (spec §8.4): a source within its platform, a platform as a whole (by its
 * header); `manual` and sources removed from the settings do not move.
 */
export function SourceGroups({ sources, sortable = false, children }: {
  sources: SourceOut[]
  sortable?: boolean
  children: (source: SourceOut, label?: string) => ReactNode
}) {
  const reorder = useReorderSources()
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }))
  const [drag, setDrag] = useState<{ active: string; over: string | null } | null>(null)

  const byPlatform = new Map<string, SourceOut[]>()
  for (const s of sources) {
    const key = sortable && !s.has_connector ? 'manual' : s.platform
    byPlatform.set(key, [...(byPlatform.get(key) ?? []), s])
  }
  const groups = [...byPlatform.entries()]

  if (!sortable) {
    return groups.map(([platform, items], i) => items.length === 1 ? (
      <Box key={platform}>{children(items[0], PLATFORM_LABELS[platform] ?? items[0].name)}</Box>
    ) : (
      <Stack key={platform} gap={0}>
        <GroupHeader platform={platform} first={i === 0} />
        {items.map((s) => <Box key={s.id} pl="sm">{children(s)}</Box>)}
      </Stack>
    ))
  }

  // Ids: `g:<platform>` — a platform group (by its header), `s:<source id>` — a source.
  const movable = (s: SourceOut) => s.in_config && s.platform !== 'manual'
  const groupOf = (dndId: string) =>
    dndId.startsWith('g:') ? dndId.slice(2) : sources.find((s) => s.id === dndId.slice(2))?.platform
  /** Where `active` goes when dropped on `over`: indexes among the groups, or within `platform`. */
  const target = (active: string, over: string): { from: number; to: number; platform?: string } | null => {
    if (active.startsWith('g:')) {
      const from = groups.findIndex(([p]) => p === active.slice(2))
      const to = groups.findIndex(([p]) => p === groupOf(over))
      return to < 0 || from === to || groups[to][0] === 'manual' ? null : { from, to }
    }
    const platform = groupOf(active)
    if (groupOf(over) !== platform) return null
    const items = byPlatform.get(platform!) ?? []
    const from = items.findIndex((s) => s.id === active.slice(2))
    const overItem = over.startsWith('g:') ? items[0] : items.find((s) => s.id === over.slice(2))
    if (!overItem || !movable(overItem)) return null
    const to = items.indexOf(overItem)
    return from === to ? null : { from, to, platform }
  }
  const indicator = (dndId: string): Indicator => {
    if (!drag?.over || drag.over !== dndId) return null
    const t = target(drag.active, drag.over)
    if (!t) return null
    return t.to < t.from ? 'top' : 'bottom'
  }
  const onDragOver = ({ active, over }: DragOverEvent) => setDrag({ active: String(active.id), over: over ? String(over.id) : null })
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    setDrag(null)
    const t = over && target(String(active.id), String(over.id))
    if (!t) return
    const next = t.platform
      ? groups.map(([p, items]) => [p, p === t.platform ? move(items, t.from, t.to) : items] as const)
      : move(groups, t.from, t.to)
    reorder.mutate(next.flatMap(([, items]) => items).filter(movable).map((s) => s.id))
  }

  return (
    <DndContext sensors={sensors} collisionDetection={pointerWithin} onDragStart={({ active }) => setDrag({ active: String(active.id), over: null })}
      onDragOver={onDragOver} onDragEnd={onDragEnd} onDragCancel={() => setDrag(null)}>
      {groups.map(([platform, items], i) => (
        <Sortable key={platform} id={`g:${platform}`} disabled={platform === 'manual' || !items.some(movable)}
          dropDisabled={!!drag && !drag.active.startsWith('g:')} indicator={indicator(`g:${platform}`)}>
          {(groupHandle) => (
            <Stack gap={0}>
              <GroupHeader platform={platform} first={i === 0} handle={groupHandle} />
              {items.map((s) => (
                <Sortable key={s.id} id={`s:${s.id}`} disabled={!movable(s)}
                  dropDisabled={!!drag && drag.active.startsWith('g:')} indicator={indicator(`s:${s.id}`)}>
                  {(handle) => (
                    <Group gap={0} wrap="nowrap" className="sortable-row">
                      {handle}
                      <Box flex={1} miw={0}>{children(s)}</Box>
                    </Group>
                  )}
                </Sortable>
              ))}
            </Stack>
          )}
        </Sortable>
      ))}
    </DndContext>
  )
}
