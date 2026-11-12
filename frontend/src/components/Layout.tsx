import { AppShell, Box, Burger, Button, Group, NavLink, RingProgress, ScrollArea, Text, ThemeIcon, Title, Tooltip, UnstyledButton } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import { IconChartBar, IconCheck, IconDatabaseSearch, IconFileCv, IconLayoutKanban, IconList, IconPlayerPlay, IconPlus, IconSchool, IconServer, IconSettings, IconSparkles } from '@tabler/icons-react'
import { useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'

import { useRunSources, useSources, useToday } from '../api/hooks'
import type { SourceOut } from '../api/types'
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

export function Layout() {
  const [opened, { toggle, close }] = useDisclosure()
  const [creating, creatingHandlers] = useDisclosure()
  const location = useLocation()
  const sources = useSources()
  const run = useRunSources()
  const [slot, setSlot] = useState<HTMLDivElement | null>(null)
  // Sources removed from the settings are shown while they still have vacancies (spec §8.1).
  const shown = (sources.data ?? []).filter((s) => s.in_config || s.platform === 'manual' || s.total > 0)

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
                <Button size="xs" leftSection={<IconPlayerPlay size={14} />} loading={run.isPending} onClick={runAll} style={{ flexShrink: 0 }}>
                  Обновить всё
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
              {(s) => (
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
              )}
            </SourceGroups>
          </Box>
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
