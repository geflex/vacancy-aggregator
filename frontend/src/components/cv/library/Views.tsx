import { Badge, Group, Table, Text, UnstyledButton } from '@mantine/core'
import {
  IconChevronDown,
  IconChevronRight,
  IconSortAscending,
  IconSortDescending,
} from '@tabler/icons-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import type { CvLibraryItem, CvLibraryQuery } from '../../../api/types'
import { levelLabel } from '../../../lib/cv'
import { EditsBadge } from '../EditsBadge'
import { formatDate } from '../../../lib/format'
import { Actions, Applications, KindIcon, Row } from './Rows'
import { COLLAPSED, itemPath, storage } from './query'
import type { RowActions } from './query'

// --- tree (spec 016 §6.1) ------------------------------------------------------------------------

/** Children right under their parent — variants, then TeX documents, then snapshots (the server's
 * order); the kind shows by the icon, no «снимки: N» / «TeX: N» rows (spec 016 §6.1, 020 §4.2).
 * With filters on, every node is open, so the matches are seen. */
export function TreeView({ items, expandAll, actions }: { items: CvLibraryItem[]; expandAll: boolean; actions: RowActions }) {
  const [collapsed, setCollapsed] = useState<Set<string>>(
    () => new Set(storage(() => JSON.parse(localStorage.getItem(COLLAPSED) ?? '[]') as string[], [])),
  )
  const toggle = (key: string) => {
    const next = new Set(collapsed)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    setCollapsed(next)
    storage(() => localStorage.setItem(COLLAPSED, JSON.stringify([...next])), undefined)
  }
  const children = new Map<string | null, CvLibraryItem[]>()
  for (const item of items) children.set(item.parent_key, [...(children.get(item.parent_key) ?? []), item])

  const node = (item: CvLibraryItem, depth: number): ReactNode => {
    const kids = children.get(item.key) ?? []
    const isCollapsed = !expandAll && collapsed.has(item.key)
    const lead = kids.length && !expandAll ? (
      <UnstyledButton onClick={() => toggle(item.key)} aria-label={isCollapsed ? 'Развернуть' : 'Свернуть'}>
        {isCollapsed ? <IconChevronRight size={16} /> : <IconChevronDown size={16} />}
      </UnstyledButton>
    ) : null
    return (
      <div key={item.key}>
        <Row item={item} depth={depth} lead={lead} actions={actions} />
        {!isCollapsed && kids.map((k) => node(k, depth + 1))}
      </div>
    )
  }
  const roots = children.get(null) ?? []
  const section = (title: string, list: CvLibraryItem[]) =>
    list.length > 0 && (
      <>
        <Text size="xs" fw={600} c="dimmed" tt="uppercase" px="md" pt="sm" pb={4} style={{ borderBottom: '1px solid var(--mantine-color-default-border)' }}>
          {title}
        </Text>
        {list.map((item) => node(item, 0))}
      </>
    )
  return (
    <div>
      {roots.filter((r) => r.kind === 'variant').map((item) => node(item, 0))}
      {section('TeX-документы', roots.filter((r) => r.kind === 'document'))}
      {section('Снимки без варианта', roots.filter((r) => r.kind === 'snapshot'))}
      {section('Файлы', roots.filter((r) => r.kind === 'file'))}
    </div>
  )
}

// --- list (spec 016 §6.2) ------------------------------------------------------------------------

export function ListView({ items, query, setQuery, actions }: {
  items: CvLibraryItem[]
  query: CvLibraryQuery
  setQuery: (p: Partial<CvLibraryQuery>) => void
  actions: RowActions
}) {
  const sort = query.sort ?? 'updated'
  const order = query.order ?? (sort === 'name' ? 'asc' : 'desc')
  const header = (label: string, key?: CvLibraryQuery['sort']) =>
    key ? (
      <UnstyledButton onClick={() => setQuery(sort === key ? { order: order === 'asc' ? 'desc' : 'asc' } : { sort: key, order: undefined })}>
        <Group gap={2} wrap="nowrap">
          <Text size="sm" fw={600}>{label}</Text>
          {sort === key && (order === 'asc' ? <IconSortAscending size={14} /> : <IconSortDescending size={14} />)}
        </Group>
      </UnstyledButton>
    ) : (
      <Text size="sm" fw={600}>{label}</Text>
    )
  return (
    <Table.ScrollContainer minWidth={900}>
      <Table highlightOnHover verticalSpacing={6}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>{header('Название', 'name')}</Table.Th>
            <Table.Th>{header('Язык')}</Table.Th>
            <Table.Th>{header('Уровень')}</Table.Th>
            <Table.Th>{header('Основа')}</Table.Th>
            <Table.Th>{header('Отклики', 'applications')}</Table.Th>
            <Table.Th>{header('Последний отклик', 'applied')}</Table.Th>
            <Table.Th>{header('Правка', 'updated')}</Table.Th>
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {items.map((item) => (
            <Table.Tr key={item.key}>
              <Table.Td maw={380}>
                <Group gap="xs" wrap="nowrap">
                  <KindIcon kind={item.kind} />
                  <Text component={Link} to={itemPath(item)} size="sm" fw={item.kind === 'variant' ? 500 : 400} truncate>{item.name}</Text>
                  {item.kind === 'variant' && <EditsBadge size="xs" count={item.edits} summary={item.edits_summary} />}
                  {item.errors > 0 && <Badge size="xs" color="red">ошибок: {item.errors}</Badge>}
                  {item.build_failed && <Badge size="xs" color="red">не собирается</Badge>}
                </Group>
                {item.vacancy && (
                  <Text component={Link} to={`/vacancies/${item.vacancy.id}`} size="xs" c="dimmed" truncate display="block">
                    → {item.vacancy.company ? `${item.vacancy.company} — ` : ''}{item.vacancy.title}
                  </Text>
                )}
              </Table.Td>
              <Table.Td>{item.lang ? item.lang.toUpperCase() : '—'}</Table.Td>
              <Table.Td>
                {item.level ? levelLabel(item.level) : '—'}
                {/* The direction under the level (spec 031 §6.3). */}
                {item.direction && <Text size="xs" c="dimmed">{item.direction}</Text>}
              </Table.Td>
              <Table.Td><Text size="sm" c="dimmed" truncate maw={180}>{item.base ?? '—'}</Text></Table.Td>
              <Table.Td><Applications item={item} compact /></Table.Td>
              <Table.Td><Text size="sm" c="dimmed" style={{ whiteSpace: 'nowrap' }}>{item.last_applied_at ? formatDate(item.last_applied_at) : '—'}</Text></Table.Td>
              <Table.Td><Text size="sm" c="dimmed" style={{ whiteSpace: 'nowrap' }}>{formatDate(item.updated_at)}</Text></Table.Td>
              <Table.Td><Actions item={item} actions={actions} /></Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  )
}
