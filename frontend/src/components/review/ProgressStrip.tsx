// One indicator and two stage lines while a run is working (spec 054 §3.8).

import { Group, Progress, Stack, Text } from '@mantine/core'
import { IconLoader2 } from '@tabler/icons-react'

import type { ReviewActiveRun } from '../../api/types'

export function ProgressStrip({ runs }: { runs: ReviewActiveRun[] }) {
  const run = runs[0]
  if (!run) return null
  const counts = run.counts
  const total = counts.total ?? 0
  const triaged = counts.triaged ?? 0
  const keep = counts.keep ?? 0
  const decided = counts.decided ?? counts.processed ?? 0
  const left = Math.max(0, total - decided)
  return (
    <Stack gap={4}>
      <Group gap={8} wrap="nowrap">
        <IconLoader2 size={16} className="va-spin" style={{ flexShrink: 0 }} />
        <Text size="sm" style={{ flex: 1 }}>
          Идёт разбор ленты · осталось решений <b>{left}</b> · новые появляются по мере готовности
        </Text>
        {runs.length > 1 && (
          <Text size="xs" c="dimmed">
            ещё прогонов: {runs.length - 1}
          </Text>
        )}
      </Group>
      <Text size="xs" c="dimmed">
        Триаж: {triaged} из {total} · Подробный разбор: {decided} из {keep} отобранных
      </Text>
      <Progress value={100} size={4} animated striped />
    </Stack>
  )
}
