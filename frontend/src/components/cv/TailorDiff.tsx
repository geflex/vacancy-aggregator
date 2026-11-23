import { Badge, Box, Group, SimpleGrid, Stack, Text } from '@mantine/core'
import { diffWords } from 'diff'
import { useMemo } from 'react'

import type { CvNewGroup, CvSkillsChange, CvStateChange, CvSuggestion } from '../../api/types'

function isComposition(value: unknown): value is CvSkillsChange {
  return typeof value === 'object' && value !== null && Array.isArray((value as CvSkillsChange).added)
}

function isState(value: unknown): value is CvStateChange {
  return typeof value === 'object' && value !== null && 'state' in value
}

function isNewGroup(value: unknown): value is CvNewGroup {
  return typeof value === 'object' && value !== null && 'name' in value && 'skills' in value
}

function isOrder(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string')
}

/** A text's change by words: removed struck through, added highlighted (spec 037 §5.1). */
function WordDiff({ before, after }: { before: string; after: string }) {
  const parts = useMemo(() => diffWords(before, after), [before, after])
  return (
    <Box p="xs" bg="var(--mantine-color-default-hover)" style={{ borderRadius: 'var(--mantine-radius-sm)' }}>
      <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>
        {parts.map((part, i) => (
          <span
            key={i}
            style={
              part.added
                ? { background: 'var(--mantine-color-green-light)', borderRadius: 2 }
                : part.removed
                  ? { background: 'var(--mantine-color-red-light)', textDecoration: 'line-through', borderRadius: 2 }
                  : undefined
            }
          >
            {part.value}
          </span>
        ))}
      </Text>
    </Box>
  )
}

function Composition({ before, after }: { before: CvSkillsChange | null; after: CvSkillsChange }) {
  return (
    <Stack gap="xs">
      {(after.removed.length > 0 || after.added.length > 0) && (
        <Group gap={4}>
          {after.removed.map((s) => <Badge key={s} size="sm" color="red" variant="light">− {s}</Badge>)}
          {after.added.map((s) => <Badge key={s} size="sm" color="green" variant="light">+ {s}</Badge>)}
        </Group>
      )}
      {before?.skills && (
        <Text size="xs" c="dimmed">Было: {before.skills.join(', ') || '—'}</Text>
      )}
      {after.skills && <Text size="sm">Стало: {after.skills.join(', ') || '—'}</Text>}
    </Stack>
  )
}

function Order({ before, after }: { before: string[]; after: string[] }) {
  return (
    <SimpleGrid cols={2} spacing="sm">
      <Stack gap={2}>
        <Text size="xs" fw={500} c="dimmed">Было</Text>
        {before.map((item, i) => (
          <Text key={`${item}-${i}`} size="sm" c={after[i] === item ? undefined : 'orange.8'}>
            {i + 1}. {item}
          </Text>
        ))}
      </Stack>
      <Stack gap={2}>
        <Text size="xs" fw={500} c="dimmed">Стало</Text>
        {after.map((item, i) => (
          <Text key={`${item}-${i}`} size="sm" c={before[i] === item ? undefined : 'green.8'} fw={before[i] === item ? undefined : 500}>
            {i + 1}. {item}
          </Text>
        ))}
      </Stack>
    </SimpleGrid>
  )
}

function State({ before, after }: { before: CvStateChange | null; after: CvStateChange }) {
  const text = (state: CvStateChange) => (state.state === 'shown' ? 'показано' : 'скрыто')
  return <Text size="sm">{before ? `${text(before)} → ` : ''}{text(after)}</Text>
}

/** What a suggestion changes, in the form of its kind (spec 037 §5.1). */
export function TailorDiff({ suggestion, groupNames = {} }: {
  suggestion: CvSuggestion
  groupNames?: Record<string, string>
}) {
  const { before, after } = suggestion
  if (typeof before === 'string' && typeof after === 'string') {
    return <WordDiff before={before} after={after} />
  }
  if (isOrder(before) && isOrder(after)) return <Order before={before} after={after} />
  if (isComposition(after)) {
    return <Composition before={isComposition(before) ? before : null} after={after} />
  }
  if (isNewGroup(after)) {
    const place = after.after ? groupNames[after.after] ?? after.after : null
    return (
      <Stack gap="xs">
        <Text size="sm">Новая группа «{after.name}»</Text>
        <Group gap={4}>{after.skills.map((s) => <Badge key={s} size="sm" variant="light">{s}</Badge>)}</Group>
        <Text size="xs" c="dimmed">{place ? `После «${place}»` : 'В конце'}</Text>
      </Stack>
    )
  }
  if (isState(after)) return <State before={isState(before) ? before : null} after={after} />
  if (isNewGroup(before)) {
    return (
      <Stack gap="xs">
        <Text size="sm">{after === null ? `Группа «${before.name}» убрана` : `Группа «${before.name}» скрыта`}</Text>
        <Group gap={4}>{before.skills.map((s) => <Badge key={s} size="sm" variant="light">{s}</Badge>)}</Group>
      </Stack>
    )
  }
  if (before === null && after === null) return null
  return (
    <Text size="sm" c="dimmed">
      {before === null || before === undefined ? 'добавлено' : String(before)} → {after === null || after === undefined ? 'убрано' : String(after)}
    </Text>
  )
}
