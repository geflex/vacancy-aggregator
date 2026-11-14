import { Anchor, Box, Card, Group, SegmentedControl, Stack, Table, Text, Title } from '@mantine/core'
import { diffLines, diffWords } from 'diff'
import { useEffect, useMemo, useState } from 'react'
import { useLocation } from 'react-router'

import { useRevisions } from '../api/hooks'
import type { FieldOut, Metadata, VacancyDetail, VacancyRevision } from '../api/types'
import { formatDate, formatDay, formatSalary, formatValue } from '../lib/format'
import { ItemAccordion } from './ItemAccordion'

/** The vacancy's history on the platform (spec 028 §4.1): what the employer changed, and when. */

export const HISTORY_ID = 'platform-history'

const KIND: Record<VacancyRevision['kind'], string> = {
  collect: 'сбор',
  refresh: 'обновление вакансии',
  by_link: 'по ссылке',
  closed: 'закрыта',
}
const LABELS: Record<string, string> = {
  title: 'Заголовок',
  description_text: 'Описание',
  url: 'Ссылка',
  followed_url: 'Ссылка на площадку',
  published_at: 'Дата публикации',
  is_archived: 'Архив',
  platform_skills: 'Навыки площадки',
}
const SALARY = 'salary'
const isSalary = (field: string) => field.startsWith('meta.salary_')

type Change = { old: unknown; new: unknown }
type Row = { field: string; label: string; change: Change }

/** The full salary before and after each revision: the current one, walked back (§3.4). */
function salaries(current: Metadata, revisions: VacancyRevision[]): Map<number, Change> {
  const result = new Map<number, Change>()
  let state: Metadata = Object.fromEntries(Object.entries(current).filter(([k]) => k.startsWith('salary_')))
  for (const r of revisions) {
    const before: Metadata = { ...state }
    for (const [field, change] of Object.entries(r.changes)) {
      if (!isSalary(field)) continue
      const key = field.slice('meta.'.length)
      if (change.old === null || change.old === undefined) delete before[key]
      else before[key] = change.old
    }
    result.set(r.id, { old: formatSalary(before), new: formatSalary(state) })
    state = before
  }
  return result
}

function rowsOf(r: VacancyRevision, labelOf: (field: string) => string, salary?: Change): Row[] {
  const rows: Row[] = []
  for (const [field, change] of Object.entries(r.changes)) {
    if (isSalary(field)) continue
    rows.push({ field, label: labelOf(field), change })
  }
  if (salary && Object.keys(r.changes).some(isSalary)) rows.unshift({ field: SALARY, label: 'Зарплата', change: salary })
  return rows
}

export function VacancyHistory({ vacancy, fields }: { vacancy: VacancyDetail; fields: FieldOut[] }) {
  const count = vacancy.revisions_count
  const revisions = useRevisions(vacancy.id, count > 0)
  // `#revision-<id>` opens that revision (spec 029 §4.3: «Вернулась» links here).
  const { hash } = useLocation()
  const fromHash = /^#revision-(\d+)$/.exec(hash)?.[1] ?? null
  const [open, setOpen] = useState<string | null>(fromHash)
  const [seenHash, setSeenHash] = useState(hash)
  if (hash !== seenHash) {
    setSeenHash(hash)
    if (fromHash) setOpen(fromHash)
  }
  useEffect(() => {
    if (fromHash) document.getElementById(HISTORY_ID)?.scrollIntoView({ behavior: 'smooth' })
  }, [fromHash])
  const items = useMemo(() => revisions.data ?? [], [revisions.data])
  const labelOf = (field: string) => {
    if (field in LABELS) return LABELS[field]
    const name = field.replace(/^meta\./, '')
    return fields.find((f) => f.name === name)?.label ?? name
  }
  const salary = useMemo(() => salaries(vacancy.source_metadata, items), [vacancy.source_metadata, items])

  return (
    <Card withBorder id={HISTORY_ID}>
      <Title order={5} mb={count ? 'xs' : 0}>История на площадке</Title>
      {!count ? (
        <Text size="sm" c="dimmed">Изменений на площадке не было с {formatDate(vacancy.first_seen_at)}</Text>
      ) : (
        <Stack gap="xs">
          <ItemAccordion
            items={items}
            keyOf={(r) => String(r.id)}
            title={(r) => `${formatDate(r.changed_at)} · ${KIND[r.kind]}`}
            summary={(r) => {
              const text = rowsOf(r, labelOf, salary.get(r.id)).map((row) => row.label.toLowerCase()).join(', ')
              return <span title={text}>{text}</span>
            }}
            actions={() => null}
            value={open}
            onChange={setOpen}
          >
            {/* Only the open revision's body: the others may never be opened. */}
            {(r) => (open === String(r.id) ? <RevisionBody rows={rowsOf(r, labelOf, salary.get(r.id))} /> : null)}
          </ItemAccordion>
          <Text size="xs" c="dimmed">Найдена {formatDate(vacancy.first_seen_at)}</Text>
        </Stack>
      )}
    </Card>
  )
}

function RevisionBody({ rows }: { rows: Row[] }) {
  const description = rows.find((r) => r.field === 'description_text')
  const archive = rows.find((r) => r.field === 'is_archived')
  const published = rows.find((r) => r.field === 'published_at')
  const skills = rows.find((r) => r.field === 'platform_skills')
  const table = rows.filter((r) => r !== description && r !== archive && r !== published && r !== skills)
  return (
    <Stack gap="sm">
      {archive && <Text size="sm">{archive.change.new ? 'Закрыта на площадке' : 'Снова открыта'}</Text>}
      {published && (
        <Text size="sm">Переопубликована: {formatDay(published.change.old as string | null)} → {formatDay(published.change.new as string | null)}</Text>
      )}
      {table.length > 0 && (
        <Table.ScrollContainer minWidth={420}>
          <Table withRowBorders={false} verticalSpacing={4} fz="sm" layout="fixed">
            <Table.Thead>
              <Table.Tr>
                <Table.Th w="25%">Поле</Table.Th>
                <Table.Th>Было</Table.Th>
                <Table.Th>Стало</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {table.map((row) => (
                <Table.Tr key={row.field}>
                  <Table.Td>{row.label}</Table.Td>
                  <Table.Td><Value row={row} side="old" /></Table.Td>
                  <Table.Td><Value row={row} side="new" /></Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      {skills && <SkillsChange change={skills.change} />}
      {description && <TextDiff change={description.change} />}
    </Stack>
  )
}

function Value({ row, side }: { row: Row; side: 'old' | 'new' }) {
  const value = row.change[side]
  if (row.field === SALARY) return <Text size="sm">{(value as string | null) ?? '—'}</Text>
  if ((row.field === 'url' || row.field === 'followed_url') && typeof value === 'string') {
    return <Anchor href={value} target="_blank" rel="noopener noreferrer" size="sm" style={{ wordBreak: 'break-all' }}>{value}</Anchor>
  }
  const text = value === null || value === undefined ? '—' : formatValue(row.field.replace(/^meta\./, ''), value)
  return <Text size="sm" style={{ overflowWrap: 'anywhere' }}>{text}</Text>
}

function SkillsChange({ change }: { change: Change }) {
  const before = new Set((change.old as string[] | null) ?? [])
  const after = new Set((change.new as string[] | null) ?? [])
  const added = [...after].filter((s) => !before.has(s))
  const removed = [...before].filter((s) => !after.has(s))
  return (
    <Stack gap={2}>
      <Text size="sm" fw={500}>Навыки площадки</Text>
      {added.length > 0 && <Text size="sm" c="green.8">добавлены: {added.join(', ')}</Text>}
      {removed.length > 0 && <Text size="sm" c="red.8">убраны: {removed.join(', ')}</Text>}
    </Stack>
  )
}

/** The description's change: by lines (default) or by words, removed struck through. */
function TextDiff({ change }: { change: Change }) {
  const [mode, setMode] = useState<'lines' | 'words'>('lines')
  const before = (change.old as string | null) ?? ''
  const after = (change.new as string | null) ?? ''
  const parts = useMemo(() => (mode === 'words' ? diffWords(before, after) : diffLines(before, after)), [mode, before, after])
  return (
    <Stack gap={4}>
      <Group justify="space-between">
        <Text size="sm" fw={500}>Описание</Text>
        <SegmentedControl size="xs" value={mode} onChange={(v) => setMode(v as 'lines' | 'words')}
          data={[{ value: 'lines', label: 'по строкам' }, { value: 'words', label: 'по словам' }]} />
      </Group>
      <Box p="xs" bg="var(--mantine-color-default-hover)" style={{ borderRadius: 'var(--mantine-radius-sm)' }}>
        <Text size="sm" className="description plain-text">
          {parts.map((p, i) => (
            <span key={i} style={
              p.added ? { background: 'var(--mantine-color-green-light)', borderRadius: 2 }
                : p.removed ? { background: 'var(--mantine-color-red-light)', textDecoration: 'line-through', borderRadius: 2 }
                  : undefined
            }>{p.value}</span>
          ))}
        </Text>
      </Box>
    </Stack>
  )
}
