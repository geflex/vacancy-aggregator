import { DndContext, PointerSensor, pointerWithin, useDraggable, useDroppable, useSensor, useSensors } from '@dnd-kit/core'
import type { DragEndEvent, DragOverEvent } from '@dnd-kit/core'
import { AppShell, Badge, Box, Burger, Button, Group, NavLink, RingProgress, ScrollArea, Stack, Text, Title, Tooltip, UnstyledButton } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import { IconChartBar, IconFileCv, IconGripVertical, IconLayoutKanban, IconList, IconPlayerPlay, IconPlus, IconServer, IconSettings, IconSparkles } from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'

import { useReorderSources, useRunSources, useSources, useToday } from '../api/hooks'
import type { SourceOut } from '../api/types'
import { PLATFORM_LABELS, RUN_STATUS, plural } from '../lib/format'
import { HeaderSlot } from '../lib/headerSlot'
import { CreateVacancyModal } from './CreateVacancyModal'

function StatusDot({ source }: { source: SourceOut }) {
  const status = source.running ? 'running' : source.last_run?.status
  if (!status) return null
  const info = RUN_STATUS[status]
  return (
    <Tooltip label={source.last_run?.error ?? info.label} multiline maw={320}>
      <Badge size="xs" circle color={info.color} variant="filled" style={{ flexShrink: 0 }}>
        {' '}
      </Badge>
    </Tooltip>
  )
}

/** Applications today against the daily goal (spec 014 §4); a link to the stats. */
function DailyProgress() {
  const today = useToday()
  const t = today.data
  if (!t) return null
  const done = t.goal !== null && t.applications >= t.goal
  const color = done ? 'green' : 'indigo'
  const hint = [
    `Откликов сегодня: ${t.applications}${t.goal !== null ? ` из ${t.goal}` : ''}`,
    t.expiring ? `Истекает сегодня: ${plural(t.expiring, 'вакансия', 'вакансии', 'вакансий')}` : null,
  ].filter(Boolean).join('\n')
  return (
    <Tooltip label={hint} multiline style={{ whiteSpace: 'pre-line' }}>
      <UnstyledButton component={Link} to="/stats">
        <Group gap={6} wrap="nowrap">
          {t.goal !== null && (
            <RingProgress size={28} thickness={4} roundCaps
              sections={[{ value: Math.min(100, (t.applications / t.goal) * 100), color }]} />
          )}
          <Text size="sm" fw={600} c={done ? 'green' : undefined} style={{ whiteSpace: 'nowrap' }}>
            {t.goal !== null ? `${t.applications} / ${t.goal}` : `Сегодня: ${t.applications}`}
          </Text>
        </Group>
      </UnstyledButton>
    </Tooltip>
  )
}

type Indicator = 'top' | 'bottom' | null

/**
 * A sidebar item (a source, or a whole platform group) dragged by its handle (spec §8.1).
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

export function Layout() {
  const [opened, { toggle, close }] = useDisclosure()
  const [creating, creatingHandlers] = useDisclosure()
  const location = useLocation()
  const sources = useSources()
  const run = useRunSources()
  const reorder = useReorderSources()
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }))
  const [drag, setDrag] = useState<{ active: string; over: string | null } | null>(null)
  const [slot, setSlot] = useState<HTMLDivElement | null>(null)

  const byPlatform = new Map<string, SourceOut[]>()
  for (const s of sources.data ?? []) {
    if (!s.in_config && s.platform !== 'manual' && s.total === 0) continue
    byPlatform.set(s.platform, [...(byPlatform.get(s.platform) ?? []), s])
  }

  // Ids: `g:<platform>` — a platform group (by its header), `s:<source id>` — a source.
  const groups = [...byPlatform.entries()]
  const movable = (s: SourceOut) => s.in_config && s.platform !== 'manual'
  const groupOf = (dndId: string) =>
    dndId.startsWith('g:') ? dndId.slice(2) : sources.data?.find((s) => s.id === dndId.slice(2))?.platform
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

  const runAll = () =>
    run.mutate(undefined, {
      onSuccess: (r) =>
        notifications.show({
          message: r.queued.length
            ? `Запущено: ${r.queued.length}${r.busy.length ? `, уже выполняются: ${r.busy.length}` : ''}`
            : 'Все источники уже выполняются',
        }),
    })

  return (
    <AppShell header={{ height: 56 }} navbar={{ width: 280, breakpoint: 'sm', collapsed: { mobile: !opened } }} padding="md">
      <AppShell.Header>
        {/* A grid: the app name above the navbar (same divider), the page title above the content. */}
        <Group h="100%" gap={0} wrap="nowrap">
          <Group h="100%" px="md" gap="sm" wrap="nowrap" w={{ sm: 280 }} style={{ flexShrink: 0 }}
            className="app-header-brand">
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" />
            <Link to="/" style={{ color: 'inherit', textDecoration: 'none' }}>
              <Title order={4} visibleFrom="xs">Агрегатор вакансий</Title>
            </Link>
          </Group>
          <Group h="100%" px="md" gap="sm" wrap="nowrap" justify="space-between" style={{ flex: 1, minWidth: 0 }}>
            <Box ref={setSlot} style={{ flex: 1, minWidth: 0 }} />
            <Group gap="sm" wrap="nowrap">
              <DailyProgress />
              <Button size="xs" variant="default" leftSection={<IconPlus size={14} />} onClick={creatingHandlers.open}>
                Создать вакансию
              </Button>
              <Button size="xs" leftSection={<IconPlayerPlay size={14} />} loading={run.isPending} onClick={runAll}>
                Обновить всё
              </Button>
            </Group>
          </Group>
        </Group>
        <CreateVacancyModal opened={creating} onClose={creatingHandlers.close} />
      </AppShell.Header>

      <AppShell.Navbar p="xs">
        <AppShell.Section grow component={ScrollArea}>
          <NavLink
            component={Link}
            to="/"
            label="Все вакансии"
            leftSection={<IconList size={16} />}
            active={location.pathname === '/'}
            onClick={close}
          />
          <NavLink
            component={Link}
            to="/applications"
            label="Отклики"
            leftSection={<IconLayoutKanban size={16} />}
            active={location.pathname === '/applications'}
            onClick={close}
          />
          <NavLink
            component={Link}
            to="/stats"
            label="Статистика"
            leftSection={<IconChartBar size={16} />}
            active={location.pathname === '/stats'}
            onClick={close}
          />
          <NavLink
            component={Link}
            to="/generations"
            label="Генерации писем"
            leftSection={<IconSparkles size={16} />}
            active={location.pathname === '/generations'}
            onClick={close}
          />
          <NavLink
            component={Link}
            to="/cv"
            label="Резюме"
            leftSection={<IconFileCv size={16} />}
            active={location.pathname.startsWith('/cv')}
            onClick={close}
          />
          <DndContext sensors={sensors} collisionDetection={pointerWithin} onDragStart={({ active }) => setDrag({ active: String(active.id), over: null })}
            onDragOver={onDragOver} onDragEnd={onDragEnd} onDragCancel={() => setDrag(null)}>
            {groups.map(([platform, items]) => (
              <Sortable key={platform} id={`g:${platform}`} disabled={platform === 'manual' || !items.some(movable)}
                dropDisabled={!!drag && !drag.active.startsWith('g:')} indicator={indicator(`g:${platform}`)}>
                {(groupHandle) => (
                  <Stack gap={0} mt="sm">
                    <Group gap={0} wrap="nowrap" className="sortable-row">
                      {groupHandle}
                      <Text size="xs" c="dimmed" tt="uppercase" fw={700} px="sm">
                        {PLATFORM_LABELS[platform] ?? platform}
                      </Text>
                    </Group>
                    {items.map((s) => (
                      <Sortable key={s.id} id={`s:${s.id}`} disabled={!movable(s)}
                        dropDisabled={!!drag && drag.active.startsWith('g:')} indicator={indicator(`s:${s.id}`)}>
                        {(handle) => (
                          <Group gap={0} wrap="nowrap" className="sortable-row">
                            {handle}
                            <Box flex={1} miw={0}>
                              <NavLink
                                component={Link}
                                to={`/feed/${s.id}`}
                                active={location.pathname === `/feed/${s.id}`}
                                onClick={close}
                                label={
                                  <Group gap={6} wrap="nowrap">
                                    <StatusDot source={s} />
                                    <Text size="sm" truncate c={s.enabled ? undefined : 'dimmed'}>
                                      {s.name}
                                    </Text>
                                  </Group>
                                }
                                rightSection={
                                  <Text size="xs" c="dimmed" style={{ whiteSpace: 'nowrap' }}>
                                    {s.total}
                                    {s.new_count > 0 && (
                                      <Text span size="xs" c="orange" fw={600}> · +{s.new_count}</Text>
                                    )}
                                  </Text>
                                }
                              />
                            </Box>
                          </Group>
                        )}
                      </Sortable>
                    ))}
                  </Stack>
                )}
              </Sortable>
            ))}
          </DndContext>
        </AppShell.Section>
        <AppShell.Section>
          <NavLink component={Link} to="/sources" label="Источники и прогоны" leftSection={<IconServer size={16} />}
            active={location.pathname.startsWith('/sources') || location.pathname === '/runs'} onClick={close} />
          <NavLink component={Link} to="/settings" label="Настройки" leftSection={<IconSettings size={16} />}
            active={location.pathname.startsWith('/settings')} onClick={close} />
        </AppShell.Section>
      </AppShell.Navbar>

      <AppShell.Main>
        <HeaderSlot value={slot}>
          <Outlet />
        </HeaderSlot>
      </AppShell.Main>
    </AppShell>
  )
}
