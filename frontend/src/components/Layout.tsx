import { AppShell, Badge, Box, Burger, Button, Group, Indicator, NavLink, Progress, RingProgress, ScrollArea, Stack, Text, ThemeIcon, Title, Tooltip, UnstyledButton } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { IconChartBar, IconCheck, IconDatabaseSearch, IconFileCv, IconLayoutKanban, IconList, IconListCheck, IconMessages, IconPlus, IconSchool, IconServer, IconSettings, IconSparkles } from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'

import { useActiveTasks, useReviewPendingCount, useSources, useToday } from '../api/hooks'
import type { ActiveTask, ActiveTaskGroup, SourceOut } from '../api/types'
import { goalColor, goalColorVar } from '../lib/deadline'
import { RUN_STATUS, plural } from '../lib/format'
import { HeaderSlot } from '../lib/headerSlot'
import { CreateVacancyModal } from './CreateVacancyModal'
import { SourceGroups } from './SourceGroups'
import { ThemeMenu } from './ThemeMenu'

function StatusDot({ source }: { source: SourceOut }) {
  const status = source.running ? 'running' : source.last_run?.status
  if (!status) return null
  const info = RUN_STATUS[status]
  return (
    <Tooltip label={source.last_run?.error ?? info.label} multiline maw={320}>
      {/* A plain 8px dot in the status colour (spec 001 §8.0). */}
      <Box w={8} h={8} bg={`var(--mantine-color-${info.color}-filled)`} style={{ borderRadius: '50%', flexShrink: 0 }} />
    </Tooltip>
  )
}

/** Applications today against the daily goal (spec 014 §4); a link to the stats. */
function DailyProgress() {
  const today = useToday()
  const t = today.data
  if (!t) return null
  const done = t.goal !== null && t.applications >= t.goal
  const hint = [
    `Откликов сегодня: ${t.applications}${t.goal !== null ? ` из ${t.goal}` : ''}`,
    t.expiring ? `Истекает сегодня: ${plural(t.expiring, 'вакансия', 'вакансии', 'вакансий')}` : null,
  ].filter(Boolean).join('\n')
  return (
    <Tooltip label={hint} multiline style={{ whiteSpace: 'pre-line' }}>
      <UnstyledButton component={Link} to="/stats">
        <Group gap={6} wrap="nowrap">
          {t.goal !== null && (done ? (
            <ThemeIcon size="1.25rem" radius="xl" color="green" aria-label="Цель выполнена"><IconCheck size={14} stroke={3} /></ThemeIcon>
          ) : (
            <RingProgress size={28} thickness={4} roundCaps
              sections={[{ value: Math.min(100, (t.applications / t.goal) * 100), color: goalColor(t.applications, t.goal) }]} />
          ))}
          <Text size="sm" fw={600} c={t.goal !== null ? goalColorVar(t.applications, t.goal) : undefined} style={{ whiteSpace: 'nowrap' }}>
            {t.goal !== null ? `${t.applications} / ${t.goal}` : `Сегодня: ${t.applications}`}
          </Text>
        </Group>
      </UnstyledButton>
    </Tooltip>
  )
}

/** One line of the sidebar tooltip: what is going on and how far (spec 049 §5). */
function TaskLine({ task }: { task: ActiveTask }) {
  const total = task.progress?.total ?? null
  const value = total && total > 0 ? (task.progress!.done / total) * 100 : null
  return (
    <Box>
      <Group gap={8} wrap="nowrap" justify="space-between" align="baseline">
        <Text size="xs" fw={600} style={{ minWidth: 0 }} truncate>{task.title}</Text>
        <Text size="xs" c="dimmed" style={{ whiteSpace: 'nowrap' }}>
          {task.status === 'running' ? 'выполняется' : 'в очереди'}
        </Text>
      </Group>
      {task.detail && <Text size="xs" c="dimmed" lineClamp={2}>{task.detail}</Text>}
      {value !== null && (
        <Group gap={6} mt={4} wrap="nowrap">
          <Progress value={value} size={4} style={{ flex: 1 }} />
          <Text size="xs" c="dimmed" style={{ whiteSpace: 'nowrap' }}>
            {task.progress!.done} / {total}
          </Text>
        </Group>
      )}
    </Box>
  )
}

/** A dot at the icon's bottom-right while there is background work (spec 049 §5). */
function TaskDot({ group, label, color, children }: {
  group?: ActiveTaskGroup
  label: string
  color: string
  children: ReactNode
}) {
  const items = group?.items ?? []
  if (!group?.count) return <>{children}</>
  return (
    <Tooltip
      multiline
      maw={340}
      openDelay={200}
      label={
        <Stack gap={8}>
          <Text size="xs" fw={700}>{label}: {group.count}</Text>
          {items.map((task, i) => <TaskLine key={`${task.kind}-${i}`} task={task} />)}
        </Stack>
      }
    >
      <Indicator
        position="bottom-end"
        size={8}
        offset={2}
        withBorder
        color={color}
        processing={items.some((t) => t.status === 'running')}
      >
        {children}
      </Indicator>
    </Tooltip>
  )
}

export function Layout() {
  const [opened, { toggle, close }] = useDisclosure()
  const [creating, creatingHandlers] = useDisclosure()
  const location = useLocation()
  const sources = useSources()
  const active = useActiveTasks()
  const reviewCount = useReviewPendingCount().data ?? 0
  const [slot, setSlot] = useState<HTMLDivElement | null>(null)
  // Sources removed from the settings are shown while they still have vacancies (spec §8.1).
  const shown = (sources.data ?? []).filter((s) => s.in_config || !s.has_connector || s.total > 0)

  return (
    <AppShell header={{ height: 60 }} navbar={{ width: 280, breakpoint: 'sm', collapsed: { mobile: !opened } }} padding="lg" withBorder={false}>
      <AppShell.Header>
        {/* A grid: the app name above the navbar (same width), the page title above the content. */}
        <Group h="100%" gap={0} wrap="nowrap">
          <Group h="100%" px="md" gap="sm" wrap="nowrap" w={{ sm: 280 }} style={{ flexShrink: 0 }}>
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" />
            {/* The logo stays when the name is hidden on a narrow screen (spec 001 §8). */}
            <Link to="/" aria-label="Агрегатор вакансий"
              style={{ color: 'inherit', textDecoration: 'none', display: 'flex', alignItems: 'center', gap: 10 }}>
              <img src="/logo.svg" alt="" width={28} height={28} style={{ display: 'block', flexShrink: 0 }} />
              <Title order={4} visibleFrom="xs">Агрегатор вакансий</Title>
            </Link>
          </Group>
          <Group h="100%" px="md" gap="sm" wrap="nowrap" justify="space-between" style={{ flex: 1, minWidth: 0 }}>
            <Box ref={setSlot} style={{ flex: 1, minWidth: 0 }} />
            <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
              {/* On a narrow screen these get clipped, so the theme icon stays reachable. */}
              <Group gap="sm" wrap="nowrap" style={{ minWidth: 0, overflowX: 'clip' }}>
                <DailyProgress />
                <Button size="xs" variant="default" leftSection={<IconPlus size={14} />} onClick={creatingHandlers.open} style={{ flexShrink: 0 }}>
                  Создать вакансию
                </Button>
              </Group>
              <Box style={{ flexShrink: 0 }}><ThemeMenu /></Box>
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
            to="/review"
            label="Разбор"
            leftSection={<IconListCheck size={16} />}
            rightSection={
              reviewCount > 0 ? (
                <Badge size="xs" variant="light">{reviewCount}</Badge>
              ) : undefined
            }
            active={location.pathname === '/review'}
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
            to="/analyst"
            label="Аналитик"
            leftSection={<IconDatabaseSearch size={16} />}
            active={location.pathname === '/analyst'}
            onClick={close}
          />
          <NavLink
            component={Link}
            to="/chats"
            label="Чаты"
            leftSection={<IconMessages size={16} />}
            active={location.pathname.startsWith('/chats')}
            onClick={close}
          />
          <NavLink
            component={Link}
            to="/interview"
            label="Подготовка"
            leftSection={<IconSchool size={16} />}
            active={location.pathname.startsWith('/interview')}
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
          <Box mt="xs">
            <SourceGroups sources={shown}>
              {(s, label) => (
                <NavLink
                  component={Link}
                  to={`/feed/${s.id}`}
                  active={location.pathname === `/feed/${s.id}`}
                  onClick={close}
                  label={
                    <Group gap={6} wrap="nowrap">
                      <StatusDot source={s} />
                      <Tooltip label={s.name} disabled={!label || label === s.name}
                        events={{ hover: true, focus: true, touch: true }}>
                        <Text size="sm" truncate c={s.enabled ? undefined : 'dimmed'}
                          tabIndex={label && label !== s.name ? 0 : undefined}>
                          {label ?? s.name}
                        </Text>
                      </Tooltip>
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
              )}
            </SourceGroups>
          </Box>
        </AppShell.Section>
        <AppShell.Section>
          <NavLink component={Link} to="/sources" label="Источники и прогоны"
            leftSection={<TaskDot group={active.data?.runs} label="Прогоны" color="blue"><IconServer size={16} /></TaskDot>}
            active={location.pathname.startsWith('/sources') || location.pathname === '/runs'} onClick={close} />
          <NavLink component={Link} to="/settings" label="Настройки"
            leftSection={<TaskDot group={active.data?.tasks} label="Задачи" color="orange"><IconSettings size={16} /></TaskDot>}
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
