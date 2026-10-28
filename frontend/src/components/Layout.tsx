import { AppShell, Badge, Box, Burger, Button, Group, NavLink, ScrollArea, Stack, Text, Title, Tooltip } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import { IconLayoutKanban, IconList, IconPlayerPlay, IconPlus, IconServer, IconSettings } from '@tabler/icons-react'
import { useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'

import { useRunSources, useSources } from '../api/hooks'
import type { SourceOut } from '../api/types'
import { PLATFORM_LABELS, RUN_STATUS } from '../lib/format'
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

export function Layout() {
  const [opened, { toggle, close }] = useDisclosure()
  const [creating, creatingHandlers] = useDisclosure()
  const location = useLocation()
  const sources = useSources()
  const run = useRunSources()
  const [slot, setSlot] = useState<HTMLDivElement | null>(null)

  const byPlatform = new Map<string, SourceOut[]>()
  for (const s of sources.data ?? []) {
    if (!s.in_config && s.platform !== 'manual' && s.total === 0) continue
    byPlatform.set(s.platform, [...(byPlatform.get(s.platform) ?? []), s])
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
            <Group gap="xs" wrap="nowrap">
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
          {[...byPlatform.entries()].map(([platform, items]) => (
            <Stack key={platform} gap={0} mt="sm">
              <Text size="xs" c="dimmed" tt="uppercase" fw={700} px="sm">
                {PLATFORM_LABELS[platform] ?? platform}
              </Text>
              {items.map((s) => (
                <NavLink
                  key={s.id}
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
              ))}
            </Stack>
          ))}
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
