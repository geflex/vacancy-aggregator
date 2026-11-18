import { Badge, Divider, Group, SimpleGrid, Stack, Switch, Text } from '@mantine/core'
import { useState } from 'react'

import type { CvCompareEditItem, CvCompareEdits, CvCompareSide } from '../../../api/types'
import { ItemAccordion } from '../../ItemAccordion'
import { EditsBadge } from '../EditsBadge'

type Group = { section: string; items: CvCompareEditItem[] }

/** The edits of one side: own and inherited, by section, down to elements (spec 032 §3.3). */
function groups(edits: CvCompareEdits, onlyDiff: boolean): Group[] {
  const out: Group[] = []
  for (const item of edits.items) {
    if (onlyDiff && item.shared) continue
    const last = out.at(-1)
    if (last?.section === item.section) last.items.push(item)
    else out.push({ section: item.section, items: [item] })
  }
  return out
}

function summary(items: CvCompareEditItem[]): string {
  const counts = new Map<string, number>()
  for (const item of items) if (item.kind) counts.set(item.kind, (counts.get(item.kind) ?? 0) + 1)
  return [...counts].map(([kind, n]) => (n > 1 ? `${kind} ${n}` : kind)).join(', ')
}

function EditRow({ item }: { item: CvCompareEditItem }) {
  const changed = item.before != null && item.after != null && item.before !== item.after
  return (
    <Group gap={6} align="flex-start" wrap="wrap">
      {item.kind && (
        <Badge size="xs" variant="light" color={item.shared ? 'gray' : 'orange'}>{item.kind}</Badge>
      )}
      <Text size="sm">{item.element}</Text>
      {changed ? (
        <Group gap={4} wrap="wrap">
          <Text size="xs" c="red" td="line-through">{item.before}</Text>
          <Text size="xs" c="green">{item.after}</Text>
        </Group>
      ) : item.after != null && item.after !== item.kind && (
        <Text size="xs" c="dimmed">{item.after}</Text>
      )}
      {item.shared && <Badge size="xs" variant="outline" color="gray">общее</Badge>}
    </Group>
  )
}

function Block({ title, empty, edits, onlyDiff, opened, setOpened }: {
  title: string
  empty: string
  edits: CvCompareEdits
  onlyDiff: boolean
  opened: string[]
  setOpened: (value: string[]) => void
}) {
  const list = groups(edits, onlyDiff)
  const count = list.reduce((n, g) => n + g.items.length, 0)
  return (
    <Stack gap={4}>
      <Group justify="space-between">
        <Text size="sm" fw={600}>{title}</Text>
        {count > 0 && <Text size="xs" c="dimmed">{count}</Text>}
      </Group>
      {!list.length ? (
        <Text size="sm" c="dimmed">{empty}</Text>
      ) : (
        <ItemAccordion
          many={{ value: opened, onChange: setOpened }}
          value={null}
          onChange={() => undefined}
          items={list}
          keyOf={(g) => g.section}
          title={(g) => g.section}
          summary={(g) => summary(g.items)}
          actions={() => null}
        >
          {(g) => (
            <Stack gap={6}>
              {g.items.map((item) => <EditRow key={`${item.ref}:${item.element}`} item={item} />)}
            </Stack>
          )}
        </ItemAccordion>
      )}
    </Stack>
  )
}

function SideEdits({ side, onlyDiff }: { side: CvCompareSide; onlyDiff: boolean }) {
  const [ownOpen, setOwnOpen] = useState<string[]>([])
  const [inheritedOpen, setInheritedOpen] = useState<string[]>([])
  return (
    <Stack gap="sm">
      <Group gap="xs" justify="space-between">
        <Group gap="xs" style={{ minWidth: 0 }}>
          <Text fw={600} truncate>{side.name}</Text>
          <Badge size="sm" variant="light">{side.lang.toUpperCase()}</Badge>
        </Group>
        <EditsBadge count={side.own.count} summary={side.own.summary} />
      </Group>
      <Divider />
      <Block
        title="Свои правки"
        empty="Своих правок нет — всё унаследовано."
        edits={side.own}
        onlyDiff={onlyDiff}
        opened={ownOpen}
        setOpened={setOwnOpen}
      />
      <Divider />
      <Block
        title="Унаследованные"
        empty={side.kind === 'base' ? 'Основа без правок — это профиль в чистом виде.' : 'Унаследованных правок нет.'}
        edits={side.inherited}
        onlyDiff={onlyDiff}
        opened={inheritedOpen}
        setOpened={setInheritedOpen}
      />
    </Stack>
  )
}

/** The «Правки» tab: both sides, own and inherited, with the shared edits marked (spec 032 §3.3). */
export function EditsCompare({ left, right }: { left: CvCompareSide; right: CvCompareSide }) {
  const [onlyDiff, setOnlyDiff] = useState(false)
  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Text size="sm" c="dimmed">
          Правки, одинаковые у обеих сторон, помечены «общее» и не выдаются за отличие.
        </Text>
        <Switch size="xs" label="Только различия" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.currentTarget.checked)} />
      </Group>
      <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="xl">
        <SideEdits side={left} onlyDiff={onlyDiff} />
        <SideEdits side={right} onlyDiff={onlyDiff} />
      </SimpleGrid>
    </Stack>
  )
}