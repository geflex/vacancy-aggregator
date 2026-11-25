import {
  ActionIcon,
  Anchor,
  Badge,
  Button,
  Card,
  Center,
  Chip,
  CloseButton,
  Group,
  Loader,
  Menu,
  Modal,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconArrowsJoin, IconNote } from '@tabler/icons-react'
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { useCompanies, useCompany, useCompanyDuplicates, useEditCompany } from '../api/hooks'
import type { Company, CompanyDuplicate } from '../api/types'
import { CompanyApplications, CompanyNotesEditor } from './Company'
import { SortHeader } from './CountSortHeader'
import { clickHint, clickSort, type ColumnSort, type SortDir } from '../lib/tableSort'
import { SaveErrors } from './SettingsForm'
import { useCompanyFilter } from '../lib/synonyms'
import { useDiscardGuard } from '../lib/unsaved'
import { QueryStatus } from './QueryStatus'

const PAGE = 100
const DUPLICATES_SHOWN = 10
const REASONS: Record<CompanyDuplicate['reason'], string> = {
  translit: 'транслитерация',
  prefix: 'начало названия',
  similar: 'похожие',
}
type Sort = 'name' | 'vacancies' | 'applications'
/** The direction a column starts with when picked (spec 021 §5). */
const FIRST: Record<Sort, SortDir> = { name: 'asc', vacancies: 'desc', applications: 'desc' }
const DEFAULT_SORT: ColumnSort<Sort> = { by: 'vacancies', dir: 'desc' }
const ascending: Record<Sort, (a: Company, b: Company) => number> = {
  name: (a, b) => a.name.localeCompare(b.name, 'ru'),
  vacancies: (a, b) => a.vacancies - b.vacancies,
  applications: (a, b) => a.applications - b.applications,
}
/** Ties: more vacancies first, then by name — whatever the direction. */
const tie = (a: Company, b: Company) => b.vacancies - a.vacancies || a.name.localeCompare(b.name, 'ru')

const lower = (s: string) => s.toLowerCase().replaceAll('ё', 'е')
const feedLink = (c: Company) => `/?company=${c.id}`

/** Settings → «Компании»: the registry, duplicate hints (spec 021 §5). */
export function CompaniesTab() {
  const companies = useCompanies()
  const duplicates = useCompanyDuplicates()
  const edit = useEditCompany()
  const [params, setParams] = useSearchParams()
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<ColumnSort<Sort>>(DEFAULT_SORT)
  const [only, setOnly] = useState<string[]>([])
  const [limit, setLimit] = useState(PAGE)
  const [allDuplicates, setAllDuplicates] = useState(false)
  const openId = params.get('company') ? Number(params.get('company')) : null
  const open = (id: number | null) =>
    setParams((p) => {
      const next = new URLSearchParams(p)
      if (id === null) next.delete('company')
      else next.set('company', String(id))
      return next
    })

  const shown = useMemo(() => {
    const needle = lower(q.trim())
    const list = (companies.data ?? []).filter(
      (c) =>
        (!needle || [c.name, c.notes, ...c.names.map((n) => n.name)].some((x) => lower(x).includes(needle))) &&
        (!only.includes('applications') || c.applications > 0) &&
        (!only.includes('notes') || c.notes.trim() !== ''),
    )
    const sign = sort.dir === 'asc' ? 1 : -1
    return list.sort((a, b) => sign * ascending[sort.by](a, b) || tie(a, b))
  }, [companies.data, q, only, sort])

  // One active column: picking another one drops the previous sort; no own order (spec 021 §5).
  const header = (by: Sort, label: string, w: number) => {
    const next = clickSort(sort, by, FIRST[by], false) ?? DEFAULT_SORT
    return (
      <SortHeader label={label} order={sort.by === by ? sort.dir : null} w={w} align={by === 'name' ? 'left' : 'right'}
        hint={clickHint(next, by === 'name' ? 'text' : 'number')} onClick={() => setSort(next)} />
    )
  }

  if (companies.data === undefined) return <QueryStatus query={companies} />
  const merge = (into: Company, from: Company) =>
    modals.openConfirmModal({
      title: `Объединить «${from.name}» в «${into.name}»?`,
      children: (
        <Text size="sm">
          Все написания и вакансии «{from.name}» перейдут к «{into.name}», заметки склеятся. Ошибочное написание потом можно отделить.
        </Text>
      ),
      labels: { confirm: 'Объединить', cancel: 'Отмена' },
      onConfirm: () => edit.mutate({ op: 'merge', id: into.id, from_id: from.id }),
    })

  return (
    <Stack>
      <Text size="sm" c="dimmed">
        Компания — каноническое название и все её написания. Написания, отличающиеся только юр. формой, пробелами и
        знаками, объединяются сами; остальные — подсказками ниже.
      </Text>
      <SaveErrors error={edit.error} />
      <Card withBorder>
        <Title order={5}>Возможные дубли ({duplicates.data?.length ?? '…'})</Title>
        <Text size="sm" c="dimmed" mb="sm">
          Пары, которые могут быть одной компанией. «Разные компании» убирает пару из подсказок навсегда.
        </Text>
        {duplicates.data === undefined && <QueryStatus query={duplicates} size="sm" py="xs" />}
        <Table.ScrollContainer minWidth={560}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Tbody>
              {(duplicates.data ?? []).slice(0, allDuplicates ? undefined : DUPLICATES_SHOWN).map((d) => (
                <Table.Tr key={`${d.a.id}-${d.b.id}`}>
                  <Table.Td>
                    <Group gap="xs" wrap="nowrap">
                      <Anchor size="sm" onClick={() => open(d.a.id)}>{d.a.name}</Anchor>
                      <Text size="xs" c="dimmed">{d.a.vacancies}</Text>
                      <Text size="sm" c="dimmed">~</Text>
                      <Anchor size="sm" onClick={() => open(d.b.id)}>{d.b.name}</Anchor>
                      <Text size="xs" c="dimmed">{d.b.vacancies}</Text>
                    </Group>
                  </Table.Td>
                  <Table.Td w={150}><Badge size="sm" variant="light" color="gray" tt="none">{REASONS[d.reason]}</Badge></Table.Td>
                  <Table.Td w={260}>
                    <Group gap="xs" justify="end" wrap="nowrap">
                      <Menu position="bottom-end">
                        <Menu.Target>
                          <Button size="compact-xs" variant="light" leftSection={<IconArrowsJoin size={12} />}>Объединить</Button>
                        </Menu.Target>
                        <Menu.Dropdown>
                          <Menu.Label>Каноническое название</Menu.Label>
                          <Menu.Item onClick={() => merge(d.a, d.b)}>{d.a.name}</Menu.Item>
                          <Menu.Item onClick={() => merge(d.b, d.a)}>{d.b.name}</Menu.Item>
                        </Menu.Dropdown>
                      </Menu>
                      <Button size="compact-xs" variant="subtle" color="gray"
                        onClick={() => edit.mutate({ op: 'distinct', a_id: d.a.id, b_id: d.b.id })}>
                        Разные компании
                      </Button>
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
              {duplicates.data?.length === 0 && (
                <Table.Tr><Table.Td><Text size="sm" c="dimmed" ta="center" py="sm">Подсказок нет</Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
        {(duplicates.data?.length ?? 0) > DUPLICATES_SHOWN && (
          <Button size="xs" variant="subtle" mt="xs" onClick={() => setAllDuplicates((v) => !v)}>
            {allDuplicates ? 'Свернуть' : `Показать все (${duplicates.data?.length})`}
          </Button>
        )}
      </Card>
      <Card withBorder>
        <Group justify="space-between" mb="sm" wrap="wrap">
          <Title order={5}>Компании ({companies.data.length})</Title>
          <Group gap="xs">
            <Chip.Group multiple value={only} onChange={setOnly}>
              <Chip size="xs" value="applications">есть отклики</Chip>
              <Chip size="xs" value="notes">есть заметки</Chip>
            </Chip.Group>
            <TextInput size="xs" placeholder="Поиск по названию, написаниям, заметкам" value={q}
              onChange={(e) => (setQ(e.currentTarget.value), setLimit(PAGE))} w={300} />
          </Group>
        </Group>
        <Table.ScrollContainer minWidth={720}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                {header('name', 'Название', 240)}
                <Table.Th>Написания</Table.Th>
                {header('vacancies', 'Вакансий', 90)}
                {header('applications', 'Откликов', 90)}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {shown.slice(0, limit).map((c) => (
                <Table.Tr key={c.id} style={{ cursor: 'pointer' }} onClick={() => open(c.id)}>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap">
                      <Text size="sm">{c.name}</Text>
                      {c.notes.trim() && (
                        <Tooltip label={c.notes} multiline w={320} style={{ whiteSpace: 'pre-wrap' }}>
                          <IconNote size={14} color="var(--mantine-color-yellow-6)" />
                        </Tooltip>
                      )}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={4}>
                      {c.names.filter((n) => n.name !== c.name).map((n) => (
                        <Badge key={n.id} size="sm" variant={n.origin === 'auto' ? 'dot' : 'light'} color="blue" tt="none">{n.name}</Badge>
                      ))}
                    </Group>
                  </Table.Td>
                  <Table.Td ta="right">
                    <Anchor component={Link} to={feedLink(c)} size="sm" onClick={(e) => e.stopPropagation()}>{c.vacancies}</Anchor>
                  </Table.Td>
                  <Table.Td ta="right"><Text size="sm" c={c.applications ? undefined : 'dimmed'}>{c.applications}</Text></Table.Td>
                </Table.Tr>
              ))}
              {!shown.length && (
                <Table.Tr><Table.Td colSpan={4}><Text size="sm" c="dimmed" ta="center" py="md">Ничего не найдено</Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
        {shown.length > limit && (
          <Button size="xs" variant="subtle" mt="xs" onClick={() => setLimit((n) => n + PAGE)}>Показать ещё</Button>
        )}
        <Text size="xs" c="dimmed" mt="xs">Написание с точкой привязано автоматически по названию без юр. формы.</Text>
      </Card>
      <CompanyModal id={openId} companies={companies.data} onClose={() => open(null)} onOpen={open} />
    </Stack>
  )
}

type ModalProps = { id: number | null; companies: Company[]; onClose: () => void; onOpen: (id: number) => void }

/** A company: rename, spellings (split one off), notes, merge another one in, applications. */
function CompanyModal({ id, companies, onClose, onOpen }: ModalProps) {
  const companyFilter = useCompanyFilter('id')
  const company = useCompany(id)
  const edit = useEditCompany()
  const [name, setName] = useState<string | null>(null)
  const [mergeFrom, setMergeFrom] = useState<string | null>(null)
  const [notesDirty, setNotesDirty] = useState(false)
  const c = company.data
  const dirty = !!c && ((name !== null && name.trim() !== c.name) || notesDirty)
  const close = useDiscardGuard(dirty, () => (setName(null), setMergeFrom(null), setNotesDirty(false), edit.reset(), onClose()), {
    text: 'Изменения компании не сохранены.',
  })
  const others = useMemo(
    () => companies.filter((o) => o.id !== id).map((o) => ({ value: String(o.id), label: `${o.name} (${o.vacancies})` })),
    [companies, id],
  )
  const split = (nameId: number, spelling: string) =>
    modals.openConfirmModal({
      title: `Отделить «${spelling}»?`,
      children: <Text size="sm">Написание станет отдельной компанией вместе с его вакансиями; пара больше не будет предлагаться как дубль.</Text>,
      labels: { confirm: 'Отделить', cancel: 'Отмена' },
      onConfirm: () => edit.mutate({ op: 'split', name_id: nameId }, { onSuccess: (d) => d && onOpen(d.id) }),
    })

  return (
    <Modal opened={id !== null} onClose={close} size="lg" title={c ? c.name : 'Компания'}>
      {!c ? (
        company.isPending ? <Center py="md"><Loader /></Center> : <SaveErrors error={company.error} />
      ) : (
        <Stack>
          <SaveErrors error={edit.error} />
          <Group align="end" gap="xs">
            <TextInput label="Каноническое название" style={{ flex: 1 }} value={name ?? c.name} onChange={(e) => setName(e.currentTarget.value)} />
            {name !== null && name.trim() !== c.name && (
              <Button loading={edit.isPending}
                onClick={() => edit.mutate({ op: 'patch', id: c.id, name }, { onSuccess: () => setName(null) })}>
                Сохранить
              </Button>
            )}
          </Group>
          <div>
            <Text size="sm" fw={500} mb={4}>Написания</Text>
            <Group gap={6}>
              {c.names.map((n) => (
                <Badge key={n.id} size="lg" variant={n.origin === 'auto' ? 'dot' : 'light'} tt="none"
                  style={{ cursor: c.names.length > 1 ? 'pointer' : undefined }}
                  onClick={c.names.length > 1 ? () => setName(n.name) : undefined}
                  rightSection={c.names.length > 1 && (
                    <Tooltip label="Отделить в отдельную компанию">
                      <CloseButton size="xs" onClick={(e) => (e.stopPropagation(), split(n.id, n.name))} />
                    </Tooltip>
                  )}>
                  {n.name} · {n.vacancies}
                </Badge>
              ))}
            </Group>
            <Text size="xs" c="dimmed" mt={4}>Клик по написанию — сделать его каноническим названием.</Text>
          </div>
          <div>
            <Text size="sm" fw={500} mb={4}>Заметки</Text>
            <CompanyNotesEditor key={c.id} companyId={c.id} notes={c.notes} onDirtyChange={setNotesDirty} />
          </div>
          <Group align="end" gap="xs">
            <Select label="Объединить с компанией" description="Её написания, вакансии и заметки перейдут сюда"
              placeholder="Начните вводить название" searchable clearable limit={50} style={{ flex: 1 }} filter={companyFilter}
              data={others} value={mergeFrom} onChange={setMergeFrom} />
            {mergeFrom && (
              <ActionIcon size="lg" variant="filled" loading={edit.isPending} aria-label="Объединить"
                onClick={() => edit.mutate({ op: 'merge', id: c.id, from_id: Number(mergeFrom) }, { onSuccess: () => setMergeFrom(null) })}>
                <IconArrowsJoin size={18} />
              </ActionIcon>
            )}
          </Group>
          <div>
            <Group justify="space-between" mb={4}>
              <Text size="sm" fw={500}>Отклики в компанию</Text>
              <Anchor component={Link} to={feedLink(c)} size="xs">Вакансии компании ({c.vacancies})</Anchor>
            </Group>
            <CompanyApplications items={c.applications_list} />
          </div>
        </Stack>
      )}
    </Modal>
  )
}
