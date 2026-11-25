import { ActionIcon, Alert, Badge, Button, Card, Group, Menu, Modal, Progress, Select, Stack, Table, Text, TextInput, Title, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconChevronDown, IconChevronRight, IconDots, IconPencil, IconPlus, IconTrash } from '@tabler/icons-react'
import { Fragment, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'

import { useEditPlaces, useInvalidateVacancies, usePlaces, useUnmatchedLocations } from '../api/hooks'
import type { PlaceIn, PlaceKind, PlacesOut } from '../api/types'
import { placeKey } from '../lib/places'
import { useDiscardGuard } from '../lib/unsaved'
import { SaveErrors } from './SettingsForm'
import { SynonymsInput } from './SkillDialogs'
import { SubmitButton } from './SubmitButton'
import { CountSortHeader } from './CountSortHeader'
import { sortByCount, useCountOrder } from '../lib/tableSort'
import { QueryStatus } from './QueryStatus'

const UNMATCHED_SHOWN = 50
const KIND_LABELS: Record<PlaceKind, string> = { country: 'Страна', city: 'Город', region: 'Регион' }

type Dialog =
  | { kind: 'node'; place: PlaceIn; editing?: string }
  | { kind: 'synonym'; text: string }
  | null

function useReload(edit: ReturnType<typeof useEditPlaces>) {
  const places = usePlaces()
  return async () => {
    edit.reset()
    await places.refetch()
  }
}

const chips = (items: string[]) =>
  items.map((x) => <Badge key={x} size="sm" variant="light" color={x.startsWith('/') ? 'grape' : 'blue'} tt="none">{x}</Badge>)

const matches = (needle: string, names: string[]) => !needle || names.some((x) => placeKey(x).includes(needle))

/** Settings → «Локации»: the places registry and location strings without a place (spec 022 §4.3). */
export function PlacesTab() {
  const places = usePlaces()
  const unmatched = useUnmatchedLocations()
  const edit = useEditPlaces()
  const reload = useReload(edit)
  const invalidate = useInvalidateVacancies()
  const [q, setQ] = useState('')
  const [open, setOpen] = useState<Set<string>>(new Set())
  const sort = useCountOrder()
  const [unmatchedLimit, setUnmatchedLimit] = useState(UNMATCHED_SHOWN)
  const [dialog, setDialog] = useState<Dialog>(null)

  // The feed and the facets follow once the background re-extraction is done.
  const stale = places.data?.stale ?? 0
  const refetchUnmatched = unmatched.refetch
  const wasStale = useRef(false)
  useEffect(() => {
    if (wasStale.current && stale === 0) {
      invalidate()
      void refetchUnmatched()
    }
    wasStale.current = stale > 0
  }, [stale, invalidate, refetchUnmatched])

  if (places.data === undefined) return <QueryStatus query={places} />
  const data = places.data
  const needle = placeKey(q)
  const byCount = <T extends { vacancies: number }>(items: T[]) => sortByCount(items, sort.order, (x) => x.vacancies)
  const countries = byCount(data.countries
    .map((c) => {
      const own = matches(needle, [c.name, c.code ?? '', ...c.synonyms])
      const cities = own ? c.cities : c.cities.filter((city) => matches(needle, [city.name, ...city.synonyms]))
      return { ...c, cities: byCount(cities), shown: own || cities.length > 0 }
    })
    .filter((c) => c.shown))
  const regions = byCount(data.regions.filter((r) => matches(needle, [r.name, ...r.synonyms])))
  const expanded = (name: string) => !!needle || open.has(name)
  const toggle = (name: string) => setOpen((s) => {
    const next = new Set(s)
    if (next.has(name)) next.delete(name)
    else next.add(name)
    return next
  })
  const remove = (kind: PlaceKind, name: string) =>
    modals.openConfirmModal({
      title: `Удалить ${KIND_LABELS[kind].toLowerCase()} «${name}» из реестра?`,
      children: (
        <Text size="sm">
          {kind === 'country' ? 'Вместе с её городами. ' : ''}Место пропадёт у вакансий, где было выведено из локации;
          ручные значения останутся.
        </Text>
      ),
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => edit.mutate({ op: 'delete', name }),
    })
  const actions = (kind: PlaceKind, place: PlaceIn, extra?: ReactNode) => (
    <Group gap={2} justify="end" wrap="nowrap">
      {extra}
      <Tooltip label="Изменить">
        <ActionIcon size="sm" variant="subtle" onClick={() => setDialog({ kind: 'node', place, editing: place.name })}><IconPencil size={14} /></ActionIcon>
      </Tooltip>
      <Tooltip label="Удалить">
        <ActionIcon size="sm" variant="subtle" color="red" onClick={() => remove(kind, place.name)}><IconTrash size={14} /></ActionIcon>
      </Tooltip>
    </Group>
  )
  const head = (
    <Table.Thead>
      <Table.Tr>
        <Table.Th w={240}>Название</Table.Th>
        <Table.Th w={60}>Код</Table.Th>
        <Table.Th>Синонимы</Table.Th>
        <CountSortHeader order={sort.order} onCycle={sort.cycle} />
        <Table.Th w={100} />
      </Table.Tr>
    </Table.Thead>
  )

  return (
    <Stack>
      <Text size="sm" c="dimmed">
        Реестр — {data.path}. По нему из локации вакансии выводится поле «Локация» (страна или город), по нему же
        ищется локация в тексте TG-постов. Каждое изменение сохраняется в файл сразу; вакансии переизвлекаются в фоне.
      </Text>
      {data.errors.length > 0 && (
        <Alert color="red" title="places.yaml с ошибками — используется прежний реестр, правки из UI недоступны">
          {data.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      <SaveErrors error={edit.error} onReload={reload} />
      {stale > 0 && (
        <Stack gap={4}>
          <Text size="sm">Переизвлечение: {data.total - stale} из {data.total}</Text>
          <Progress value={(100 * (data.total - stale)) / Math.max(data.total, 1)} animated />
        </Stack>
      )}
      <Card withBorder>
        <Group justify="space-between" mb="sm">
          <Title order={5}>Страны ({data.countries.length})</Title>
          <Group gap="xs">
            <TextInput size="xs" placeholder="Поиск по названию, коду и синонимам" value={q} onChange={(e) => setQ(e.currentTarget.value)} w={280} />
            <Button size="xs" leftSection={<IconPlus size={14} />}
              onClick={() => setDialog({ kind: 'node', place: { kind: 'country', name: '', synonyms: [] } })}>Страна</Button>
          </Group>
        </Group>
        <Table.ScrollContainer minWidth={640}>
          <Table verticalSpacing={4} highlightOnHover>
            {head}
            <Table.Tbody>
              {countries.map((c) => (
                <Fragment key={c.name}>
                  <Table.Tr>
                    <Table.Td>
                      <Group gap={4} wrap="nowrap">
                        <ActionIcon size="xs" variant="subtle" color="gray" disabled={!c.cities.length} onClick={() => toggle(c.name)}
                          aria-label={expanded(c.name) ? 'Свернуть' : 'Раскрыть'}>
                          {expanded(c.name) ? <IconChevronDown size={12} /> : <IconChevronRight size={12} />}
                        </ActionIcon>
                        <Text size="sm" fw={500}>{c.name}</Text>
                        {c.cities.length > 0 && <Text size="xs" c="dimmed">{c.cities.length}</Text>}
                      </Group>
                    </Table.Td>
                    <Table.Td><Text size="sm" c="dimmed">{c.code}</Text></Table.Td>
                    <Table.Td><Group gap={4}>{chips(c.synonyms)}</Group></Table.Td>
                    <Table.Td ta="right"><Text size="sm">{c.vacancies}</Text></Table.Td>
                    <Table.Td>
                      {actions('country', { kind: 'country', name: c.name, code: c.code, synonyms: c.synonyms },
                        <Tooltip label="Добавить город">
                          <ActionIcon size="sm" variant="subtle"
                            onClick={() => setDialog({ kind: 'node', place: { kind: 'city', name: '', synonyms: [], country: c.name } })}>
                            <IconPlus size={14} />
                          </ActionIcon>
                        </Tooltip>)}
                    </Table.Td>
                  </Table.Tr>
                  {expanded(c.name) && c.cities.map((city) => (
                    <Table.Tr key={city.name}>
                      <Table.Td pl={40}><Text size="sm">{city.name}</Text></Table.Td>
                      <Table.Td />
                      <Table.Td><Group gap={4}>{chips(city.synonyms)}</Group></Table.Td>
                      <Table.Td ta="right"><Text size="sm">{city.vacancies}</Text></Table.Td>
                      <Table.Td>{actions('city', { kind: 'city', name: city.name, synonyms: city.synonyms, country: c.name })}</Table.Td>
                    </Table.Tr>
                  ))}
                </Fragment>
              ))}
              {!countries.length && (
                <Table.Tr><Table.Td colSpan={5}><Text size="sm" c="dimmed" ta="center" py="md">Ничего не найдено</Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>
      <Card withBorder>
        <Group justify="space-between" mb="sm">
          <div>
            <Title order={5}>Регионы ({data.regions.length})</Title>
            <Text size="sm" c="dimmed">Места, которые не страна: «Весь мир», «Европа». Под страны не разворачиваются.</Text>
          </div>
          <Button size="xs" leftSection={<IconPlus size={14} />}
            onClick={() => setDialog({ kind: 'node', place: { kind: 'region', name: '', synonyms: [] } })}>Регион</Button>
        </Group>
        <Table.ScrollContainer minWidth={640}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={240}>Название</Table.Th>
                <Table.Th>Синонимы</Table.Th>
                <CountSortHeader order={sort.order} onCycle={sort.cycle} />
                <Table.Th w={100} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {regions.map((r) => (
                <Table.Tr key={r.name}>
                  <Table.Td w={240}><Text size="sm" fw={500}>{r.name}</Text></Table.Td>
                  <Table.Td><Group gap={4}>{chips(r.synonyms)}</Group></Table.Td>
                  <Table.Td w={90} ta="right"><Text size="sm">{r.vacancies}</Text></Table.Td>
                  <Table.Td w={100}>{actions('region', { kind: 'region', name: r.name, synonyms: r.synonyms })}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>
      <IgnoreCard key={data.ignore.join('\n')} data={data} />
      <Card withBorder>
        <Title order={5}>Нераспознанные локации ({unmatched.data?.length ?? '…'})</Title>
        <Text size="sm" c="dimmed" mb="sm">
          Строки локации с площадки, в которых не нашлось ни одного места реестра, и неизвестные коды стран, — по числу
          вакансий.
        </Text>
        <Table.ScrollContainer minWidth={480}>
          <Table verticalSpacing={4} highlightOnHover>
            <Table.Tbody>
              {(unmatched.data ?? []).slice(0, unmatchedLimit).map((u) => (
                <Table.Tr key={u.text}>
                  <Table.Td><Text size="sm">{u.text}</Text></Table.Td>
                  <Table.Td w={90} ta="right"><Text size="sm">{u.vacancies}</Text></Table.Td>
                  <Table.Td w={50}>
                    <Menu position="bottom-end">
                      <Menu.Target><ActionIcon size="sm" variant="subtle"><IconDots size={14} /></ActionIcon></Menu.Target>
                      <Menu.Dropdown>
                        <Menu.Item onClick={() => setDialog({ kind: 'node', place: { kind: 'city', name: u.text, synonyms: [], country: null } })}>
                          Добавить городом в …
                        </Menu.Item>
                        <Menu.Item onClick={() => setDialog({ kind: 'synonym', text: u.text })}>Добавить синонимом к …</Menu.Item>
                        <Menu.Item onClick={() => edit.mutate({ op: 'ignore', text: u.text })}>Игнорировать</Menu.Item>
                      </Menu.Dropdown>
                    </Menu>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
        {(unmatched.data?.length ?? 0) > unmatchedLimit && (
          <Button size="xs" variant="subtle" mt="xs" onClick={() => setUnmatchedLimit((n) => n + UNMATCHED_SHOWN)}>Показать ещё</Button>
        )}
      </Card>
      {dialog?.kind === 'node' && (
        <NodeForm data={data} start={dialog.place} editing={dialog.editing} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === 'synonym' && <SynonymForm data={data} text={dialog.text} onClose={() => setDialog(null)} />}
    </Stack>
  )
}

/** `ignore`: fragments of a location that are not places; remounted when the saved list changes. */
function IgnoreCard({ data }: { data: PlacesOut }) {
  const edit = useEditPlaces()
  const [ignore, setIgnore] = useState(data.ignore)
  const changed = ignore.join('\n') !== data.ignore.join('\n')
  return (
    <Card withBorder>
      <Title order={5} mb={4}>Игнорировать</Title>
      <SynonymsInput label="" value={ignore} onChange={setIgnore}
        description="Фрагменты локации, которые не места («Remote», «Фриланс»): строка только из них не попадает в «Нераспознанные»." />
      <Group justify="flex-end" mt="xs">
        <Button size="xs" disabled={!changed} loading={edit.isPending} onClick={() => edit.mutate({ op: 'set-ignore', ignore })}>
          Сохранить
        </Button>
      </Group>
    </Card>
  )
}

/** A country (name, code, synonyms), a city (name, country, synonyms) or a region. */
function NodeForm({ data, start, editing, onClose }: { data: PlacesOut; start: PlaceIn; editing?: string; onClose: () => void }) {
  const [name, setName] = useState(start.name)
  const [code, setCode] = useState(start.code ?? '')
  const [country, setCountry] = useState<string | null>(start.country ?? null)
  const [synonyms, setSynonyms] = useState<string[]>(start.synonyms)
  const dirty = name !== start.name || code !== (start.code ?? '') || country !== (start.country ?? null)
    || JSON.stringify(synonyms) !== JSON.stringify(start.synonyms)
  const close = useDiscardGuard(dirty, onClose, { text: 'Изменения места не сохранены.' })
  const edit = useEditPlaces()
  const reload = useReload(edit)
  const place: PlaceIn = {
    kind: start.kind,
    name: name.trim(),
    synonyms,
    code: start.kind === 'country' ? code.trim().toUpperCase() || null : undefined,
    country: start.kind === 'city' ? country : undefined,
  }
  const renamed = !!editing && placeKey(editing) !== placeKey(place.name)
  const save = () =>
    edit.mutate(editing ? { op: 'update', name: editing, place } : { op: 'add', place }, { onSuccess: onClose })
  return (
    <Modal opened onClose={close} size="lg"
      title={editing ? `${KIND_LABELS[start.kind]} «${editing}»` : `${KIND_LABELS[start.kind]}: новая запись`}>
      <Stack gap="sm">
        <SaveErrors error={edit.error} onReload={reload} />
        <TextInput label="Каноническое название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)}
          description={renamed ? `Старое название «${editing}» станет синонимом, ручные значения у вакансий переименуются.` : undefined} />
        {start.kind === 'country' && (
          <TextInput label="Код ISO 3166-1" description="Две латинские буквы: PL, US. Площадки, отдающие код страны (hh), — по нему." w={260}
            maxLength={2} value={code} onChange={(e) => setCode(e.currentTarget.value)} />
        )}
        {start.kind === 'city' && (
          <Select label="Страна" searchable data={data.countries.map((c) => c.name)} value={country} onChange={setCountry}
            nothingFoundMessage="Нет такой страны" allowDeselect={false} />
        )}
        <SynonymsInput value={synonyms} onChange={setSynonyms} description="Другие написания: Warsaw, Warszawa." />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton loading={edit.isPending} disabled={!place.name || (start.kind === 'city' && !country)} onClick={save}>Сохранить</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}

/** A location string (a fragment of it) as a synonym of any node. */
function SynonymForm({ data, text, onClose }: { data: PlacesOut; text: string; onClose: () => void }) {
  const [synonym, setSynonym] = useState(text)
  const [target, setTarget] = useState<string | null>(null)
  const edit = useEditPlaces()
  const reload = useReload(edit)
  const close = useDiscardGuard(synonym !== text || target !== null, onClose, { text: 'Синоним не добавлен.' })
  const options = [
    ...data.countries.map((c) => ({
      group: c.name,
      items: [{ value: c.name, label: `${c.name} (страна)` }, ...c.cities.map((city) => ({ value: city.name, label: city.name }))],
    })),
    { group: 'Регионы', items: data.regions.map((r) => ({ value: r.name, label: r.name })) },
  ]
  const save = () => target && edit.mutate({ op: 'synonym', name: target, synonym: synonym.trim() }, { onSuccess: onClose })
  return (
    <Modal opened onClose={close} title="Синоним места" size="lg">
      <Stack gap="sm">
        <SaveErrors error={edit.error} onReload={reload} />
        <TextInput label="Синоним" value={synonym} onChange={(e) => setSynonym(e.currentTarget.value)}
          description="Оставьте только название места — например, «Szczecin» из «Szczecin, Zachodniopomorskie»" />
        <Select label="Место" searchable data-autofocus data={options} value={target} onChange={setTarget} nothingFoundMessage="Нет такого места" />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton loading={edit.isPending} disabled={!target || !synonym.trim()} onClick={save}>Добавить синоним</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}
