import {
  ActionIcon,
  Button,
  Collapse,
  Group,
  MultiSelect,
  NumberInput,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Switch,
  TagsInput,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { DateInput } from '@mantine/dates'
import { useDisclosure } from '@mantine/hooks'
import { IconAdjustments, IconHelp, IconSearch, IconX } from '@tabler/icons-react'
import { useEffect, useState } from 'react'

import { useFacets } from '../api/hooks'
import type { FeedFilters } from '../api/types'
import { useLabels } from '../lib/applications'
import { VALUE_LABELS } from '../lib/format'

const QUERY_HELP = (
  <Text size="sm">
    Слова ищутся с учётом словоформ. <b>AND</b> (или пробел), <b>OR</b>, <b>NOT</b> или <b>-слово</b>, скобки,{' '}
    <b>"точная фраза"</b>, префикс <b>back*</b>.
    <br />
    Пример: <code>python AND (django OR fastapi) -стажёр</code>
  </Text>
)

function options(values: [string, number][] | undefined, field?: string) {
  return (values ?? []).map(([v, n]) => ({ value: v, label: `${(field && VALUE_LABELS[field]?.[v]) ?? v} (${n})` }))
}

function enumOptions(field: string, facetValues: [string, number][] | undefined) {
  const counts = new Map(facetValues ?? [])
  return Object.entries(VALUE_LABELS[field] ?? {}).map(([value, label]) => ({
    value,
    label: counts.has(value) ? `${label} (${counts.get(value)})` : label,
  }))
}

const ENGLISH = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2', 'native'].map((v) => ({ value: v, label: `от ${v}` }))

interface Props {
  filters: FeedFilters
  onChange: (next: FeedFilters) => void
  activeCount: number
  sourceId?: string
}

export function FiltersPanel({ filters, onChange, activeCount, sourceId }: Props) {
  const [opened, { toggle }] = useDisclosure(activeCount > 0)
  const [q, setQ] = useState(filters.q ?? '')
  const facets = useFacets(sourceId)
  const fv = facets.data?.values ?? {}
  const labels = useLabels()
  const catalog = labels.catalog

  useEffect(() => setQ(filters.q ?? ''), [filters.q])

  const set = (patch: Partial<FeedFilters>) => onChange({ ...filters, ...patch })
  const date = (value: string | null) => (value ? new Date(value).toISOString() : undefined)

  return (
    <Paper withBorder p="sm" mb="md">
      <Group gap="xs" wrap="nowrap">
        <TextInput
          flex={1}
          placeholder='Поиск: python AND (django OR fastapi) -стажёр'
          leftSection={<IconSearch size={16} />}
          value={q}
          onChange={(e) => setQ(e.currentTarget.value)}
          onKeyDown={(e) => e.key === 'Enter' && set({ q: q || undefined })}
          onBlur={() => q !== (filters.q ?? '') && set({ q: q || undefined })}
          rightSection={
            <Tooltip label={QUERY_HELP} multiline w={360} withArrow>
              <IconHelp size={16} style={{ cursor: 'help' }} />
            </Tooltip>
          }
        />
        <Select
          w={190}
          value={filters.sort ?? 'published'}
          onChange={(v) => set({ sort: (v as FeedFilters['sort']) ?? undefined })}
          data={[
            { value: 'published', label: 'По дате публикации' },
            { value: 'first_seen', label: 'По дате обнаружения' },
            { value: 'relevance', label: 'По релевантности', disabled: !filters.q },
            { value: 'priority', label: 'По приоритету' },
          ]}
          allowDeselect={false}
        />
        <Button variant={opened ? 'light' : 'default'} leftSection={<IconAdjustments size={16} />} onClick={toggle}>
          Фильтры{activeCount ? ` (${activeCount})` : ''}
        </Button>
        {activeCount > 0 && (
          <Tooltip label="Сбросить фильтры">
            <ActionIcon variant="subtle" size="lg" onClick={() => onChange({ q: filters.q, sort: filters.sort })}>
              <IconX size={18} />
            </ActionIcon>
          </Tooltip>
        )}
      </Group>

      <Collapse expanded={opened}>
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} mt="sm" spacing="sm">
          <TextInput label="Компания" value={filters.company ?? ''} onChange={(e) => set({ company: e.currentTarget.value || undefined })} />
          <MultiSelect label="Локация" searchable data={options(fv.location)} value={filters.location ?? []} onChange={(v) => set({ location: v })} />
          <MultiSelect label="Формат" data={enumOptions('work_format', fv.work_format)} value={filters.work_format ?? []} onChange={(v) => set({ work_format: v })} />
          <MultiSelect label="Грейд" data={enumOptions('seniority', fv.seniority)} value={filters.seniority ?? []} onChange={(v) => set({ seniority: v })} />
          <Group grow gap="xs" align="end">
            <NumberInput label="Зарплата от" thousandSeparator=" " min={0} value={filters.salary_min ?? ''} onChange={(v) => set({ salary_min: v === '' ? undefined : Number(v) })} />
            <NumberInput label="до" thousandSeparator=" " min={0} value={filters.salary_max ?? ''} onChange={(v) => set({ salary_max: v === '' ? undefined : Number(v) })} />
          </Group>
          <Select label="Валюта" clearable data={options(fv.salary_currency)} value={filters.currency ?? null} onChange={(v) => set({ currency: v ?? undefined })} />
          <MultiSelect label="Занятость" data={enumOptions('employment', fv.employment)} value={filters.employment ?? []} onChange={(v) => set({ employment: v })} />
          <Select label="Английский" clearable data={ENGLISH} value={filters.english_min ?? null} onChange={(v) => set({ english_min: v ?? undefined })} />
          <Group grow gap="xs" align="end">
            <NumberInput label="Опыт от, лет" min={0} value={filters.experience_min ?? ''} onChange={(v) => set({ experience_min: v === '' ? undefined : Number(v) })} />
            <NumberInput label="до" min={0} value={filters.experience_max ?? ''} onChange={(v) => set({ experience_max: v === '' ? undefined : Number(v) })} />
          </Group>
          <MultiSelect label="Специализация" searchable data={options(fv.specialization)} value={filters.specialization ?? []} onChange={(v) => set({ specialization: v })} />
          <MultiSelect label="Навыки" searchable data={options(fv.skills)} value={filters.skills ?? []} onChange={(v) => set({ skills: v })} />
          <MultiSelect label="Теги" searchable data={options(fv.tags)} value={filters.tags ?? []} onChange={(v) => set({ tags: v })} />
          <DateInput label="Опубликовано с" clearable valueFormat="DD.MM.YYYY" value={filters.published_from ? new Date(filters.published_from) : null} onChange={(v) => set({ published_from: date(v as string | null) })} />
          <DateInput label="по" clearable valueFormat="DD.MM.YYYY" value={filters.published_to ? new Date(filters.published_to) : null} onChange={(v) => set({ published_to: date(v as string | null) })} />
          <TagsInput
            label="Доп. поля"
            description="ключ:значение, напр. hh.schedule:FIVE"
            data={(facets.data?.extra_keys ?? []).map((k) => `${k}:`)}
            value={filters.extra ?? []}
            onChange={(v) => set({ extra: v.filter((x) => x.includes(':') && !x.endsWith(':')) })}
          />
          <div>
            <Text size="sm" fw={500} mb={4}>
              Контакты
            </Text>
            <SegmentedControl
              fullWidth
              size="xs"
              value={filters.has_contacts === undefined ? 'any' : String(filters.has_contacts)}
              onChange={(v) => set({ has_contacts: v === 'any' ? undefined : v === 'true' })}
              data={[
                { value: 'any', label: 'Все' },
                { value: 'true', label: 'Есть' },
                { value: 'false', label: 'Нет' },
              ]}
            />
          </div>
          <MultiSelect label="Приоритет" data={(catalog?.priorities ?? []).map((p) => ({ value: String(p.value), label: p.label }))}
            value={(filters.priority ?? []).map(String)} onChange={(v) => set({ priority: v.map(Number) })} />
          <div>
            <Text size="sm" fw={500} mb={4}>
              Отклик
            </Text>
            <SegmentedControl
              fullWidth
              size="xs"
              value={filters.has_application === undefined ? 'any' : String(filters.has_application)}
              onChange={(v) => set({ has_application: v === 'any' ? undefined : v === 'true' })}
              data={[
                { value: 'any', label: 'Все' },
                { value: 'true', label: 'Есть' },
                { value: 'false', label: 'Нет' },
              ]}
            />
          </div>
          <div>
            <Text size="sm" fw={500} mb={4}>
              Слинкована
            </Text>
            <SegmentedControl
              fullWidth
              size="xs"
              value={filters.linked === undefined ? 'any' : String(filters.linked)}
              onChange={(v) => set({ linked: v === 'any' ? undefined : v === 'true' })}
              data={[
                { value: 'any', label: 'Все' },
                { value: 'true', label: 'Да' },
                { value: 'false', label: 'Нет' },
              ]}
            />
          </div>
          <MultiSelect label="Этап" data={catalog?.stages ?? []} value={filters.stage ?? []} onChange={(v) => set({ stage: v })} />
          <MultiSelect label="Итог" data={[...(catalog?.outcomes ?? []), { value: 'none', label: 'итога нет' }]}
            value={filters.outcome ?? []} onChange={(v) => set({ outcome: v })} />
          <Group gap="lg" style={{ gridColumn: '1 / -1' }}>
            <Switch label="Только с ручными правками" checked={!!filters.only_overrides} onChange={(e) => set({ only_overrides: e.currentTarget.checked || undefined })} />
            <Switch label="Показывать скрытые" checked={!!filters.show_hidden} onChange={(e) => set({ show_hidden: e.currentTarget.checked || undefined })} />
            <Switch label="Скрыть архивные" checked={filters.show_archived === false} onChange={(e) => set({ show_archived: e.currentTarget.checked ? false : undefined })} />
            {!sourceId && (
              <Switch label="Без дедупликации" checked={filters.dedup === false} onChange={(e) => set({ dedup: e.currentTarget.checked ? false : undefined })} />
            )}
          </Group>
        </SimpleGrid>
      </Collapse>
    </Paper>
  )
}
