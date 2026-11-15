import {
  ActionIcon,
  Button,
  Card,
  Checkbox,
  Collapse,
  Group,
  MultiSelect,
  Select,
  Stack,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { DateInput } from '@mantine/dates'
import { useDebouncedValue } from '@mantine/hooks'
import {
  IconFilter,
  IconSearch,
  IconSortAscending,
  IconSortDescending,
  IconX,
} from '@tabler/icons-react'
import { useEffect, useState } from 'react'
import { useCvVariants } from '../../../api/hooks'
import type { CvLibraryKind, CvLibraryQuery } from '../../../api/types'
import { useLabels } from '../../../lib/applications'
import { LANGS, LEVELS } from '../../../lib/cv'
import { useDirectionNames } from '../../../lib/cvDirections'
import { KINDS, SORTS, hasFilters } from './query'

// --- filters -------------------------------------------------------------------------------------

export function Filters({ query, setQuery }: { query: CvLibraryQuery; setQuery: (p: Partial<CvLibraryQuery>) => void }) {
  const { catalog } = useLabels()
  const variants = useCvVariants().data ?? []
  const directionNames = useDirectionNames(...(query.directions ?? []))
  const [search, setSearch] = useState(query.q ?? '')
  const [debounced] = useDebouncedValue(search, 300)
  useEffect(() => {
    if ((debounced || undefined) !== query.q) setQuery({ q: debounced || undefined })
  }, [debounced]) // eslint-disable-line react-hooks/exhaustive-deps
  const [more, setMore] = useState(() =>
    Boolean(query.langs || query.levels || query.directions || query.base_id || query.applied !== undefined || query.stages || query.outcomes || query.date_from || query.date_to || query.errors || query.build_errors),
  )
  const order = query.order ?? (query.sort === 'name' ? 'asc' : 'desc')
  const reset = () => {
    setSearch('')
    setQuery({
      q: undefined, kinds: undefined, langs: undefined, levels: undefined, directions: undefined, base_id: undefined, applied: undefined,
      stages: undefined, outcomes: undefined, date_field: undefined, date_from: undefined, date_to: undefined,
      errors: undefined, build_errors: undefined,
    })
  }
  return (
    <Card withBorder p="sm">
      <Stack gap="xs">
        <Group gap="xs" wrap="wrap">
          <TextInput placeholder="Название, компания, вакансия" leftSection={<IconSearch size={14} />} style={{ flex: 1, minWidth: 220 }}
            value={search} onChange={(e) => setSearch(e.currentTarget.value)}
            rightSection={search ? <ActionIcon size="sm" variant="subtle" onClick={() => setSearch('')}><IconX size={12} /></ActionIcon> : null} />
          <MultiSelect placeholder={query.kinds?.length ? undefined : 'Все типы'} data={KINDS} value={query.kinds ?? []} w={260}
            onChange={(v) => setQuery({ kinds: v.length ? (v as CvLibraryKind[]) : undefined })} clearable />
          <Select data={SORTS} value={query.sort ?? 'updated'} w={210} allowDeselect={false}
            onChange={(v) => setQuery({ sort: (v as CvLibraryQuery['sort']) ?? undefined, order: undefined })} />
          <Tooltip label={order === 'asc' ? 'По возрастанию' : 'По убыванию'}>
            <ActionIcon variant="default" size="lg" onClick={() => setQuery({ order: order === 'asc' ? 'desc' : 'asc' })}>
              {order === 'asc' ? <IconSortAscending size={16} /> : <IconSortDescending size={16} />}
            </ActionIcon>
          </Tooltip>
          <Button variant={more ? 'light' : 'default'} leftSection={<IconFilter size={14} />} onClick={() => setMore((m) => !m)}>Фильтры</Button>
          {hasFilters(query) && <Button variant="subtle" color="gray" onClick={reset}>Сбросить</Button>}
        </Group>
        <Collapse expanded={more}>
          <Group gap="xs" align="flex-end" wrap="wrap">
            <MultiSelect label="Язык" data={LANGS} value={query.langs ?? []} w={150} clearable
              onChange={(v) => setQuery({ langs: v.length ? v : undefined })} />
            <MultiSelect label="Уровень" data={LEVELS} value={query.levels ?? []} w={220} clearable
              onChange={(v) => setQuery({ levels: v.length ? v : undefined })} />
            {/* Spec 031 §6.3: by the direction's specialization. */}
            {directionNames.length > 0 && (
              <MultiSelect label="Направление" data={directionNames} value={query.directions ?? []} w={220} clearable
                onChange={(v) => setQuery({ directions: v.length ? v : undefined })} />
            )}
            <Select label="Основа" placeholder="любая" searchable clearable w={220} value={query.base_id ? String(query.base_id) : null}
              data={variants.map((v) => ({ value: String(v.id), label: v.name }))}
              onChange={(v) => setQuery({ base_id: v ? Number(v) : undefined })} />
            <Select label="Отклики" w={150} allowDeselect={false}
              value={query.applied === undefined || query.applied === null ? 'any' : String(query.applied)}
              data={[{ value: 'any', label: 'все' }, { value: 'true', label: 'есть' }, { value: 'false', label: 'нет' }]}
              onChange={(v) => setQuery({ applied: v === 'true' ? true : v === 'false' ? false : undefined })} />
            <MultiSelect label="Этап отклика" w={220} clearable value={query.stages ?? []}
              data={(catalog?.stages ?? []).map((s) => ({ value: s.value, label: s.label }))}
              onChange={(v) => setQuery({ stages: v.length ? v : undefined })} />
            <MultiSelect label="Итог" w={200} clearable value={query.outcomes ?? []}
              data={(catalog?.outcomes ?? []).map((s) => ({ value: s.value, label: s.label }))}
              onChange={(v) => setQuery({ outcomes: v.length ? v : undefined })} />
          </Group>
          <Group gap="xs" align="flex-end" mt="xs" wrap="wrap">
            <Select label="Период" w={170} allowDeselect={false} value={query.date_field ?? 'updated'}
              data={[{ value: 'updated', label: 'дата правки' }, { value: 'applied', label: 'дата отклика' }]}
              onChange={(v) => setQuery({ date_field: v === 'applied' ? 'applied' : undefined })} />
            <DateInput placeholder="с" clearable valueFormat="DD.MM.YYYY" w={140} value={query.date_from ?? null}
              onChange={(v) => setQuery({ date_from: (v as string | null) || undefined })} />
            <DateInput placeholder="по" clearable valueFormat="DD.MM.YYYY" w={140} value={query.date_to ?? null}
              onChange={(v) => setQuery({ date_to: (v as string | null) || undefined })} />
            <Checkbox label="есть ошибки" checked={!!query.errors} onChange={(e) => setQuery({ errors: e.currentTarget.checked || undefined })} mb={8} />
            <Checkbox label="не собирается (TeX)" checked={!!query.build_errors}
              onChange={(e) => setQuery({ build_errors: e.currentTarget.checked || undefined })} mb={8} />
          </Group>
        </Collapse>
      </Stack>
    </Card>
  )
}
