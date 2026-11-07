import {
  ActionIcon,
  Badge,
  Button,
  Checkbox,
  CloseButton,
  Drawer,
  Group,
  Input,
  type InputWrapperProps,
  MultiSelect,
  NumberInput,
  Paper,
  SegmentedControl,
  type SegmentedControlProps,
  Select,
  SimpleGrid,
  Switch,
  TagsInput,
  Stack,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core'
import { DateInput } from '@mantine/dates'
import { useDisclosure } from '@mantine/hooks'
import { IconAdjustments, IconBan, IconSortAscending, IconSortDescending, IconExclamationMark, IconHelp, IconLayoutSidebarRightCollapse, IconSearch, IconShieldCheck, IconX } from '@tabler/icons-react'
import type { ReactNode } from 'react'
import { useEffect, useState } from 'react'

import { useCvDocuments, useCvProfile, useCvVariants, useFacets } from '../api/hooks'
import type { FeedFilters } from '../api/types'
import { useLabels } from '../lib/applications'
import { filterBadges } from '../lib/filterBadges'
import { VALUE_LABELS } from '../lib/format'
import { placeKey, usePlaceIndex } from '../lib/places'
import { PlaceSelect } from './PlaceSelect'
import { SavedFilters } from './SavedFilters'
import { useCompanyFilter, useSkillFilter, useSpecializationFilter } from '../lib/synonyms'

const QUERY_HELP = (
  <Text size="sm">
    Слова ищутся с учётом словоформ. <b>AND</b> (или пробел), <b>OR</b>, <b>NOT</b> или <b>-слово</b>, скобки,{' '}
    <b>'фраза'</b> (слова подряд), <b>"точное совпадение"</b> (без словоформ), префикс <b>back*</b>.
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

const NONE = '__none__' // «не задано» item of a list filter (spec §8.2)
const NONE_ITEM = { value: NONE, label: 'не задано' }

const CONFIRMED_HELP = (
  <Text size="sm">
    <b>Только подтверждённые.</b> Искать выбранные значения только среди подтверждённых: с площадки, введённых
    вручную и извлечённых из текста, но подтверждённых. Компания «Acme»: вакансии, где «Acme» только извлечено из
    текста, не попадают. С «исключить» уходят только вакансии с подтверждённым значением — остаются те, где оно не
    подтверждено. На «не задано» не влияет.
  </Text>
)

/** An icon switch of a filter mode in a field label, lit when on, with the mode explained in a tooltip. */
function ModeToggle({ on, onChange, icon, color, help }: {
  on: boolean
  onChange: (on: boolean) => void
  icon: ReactNode
  color: string
  help: ReactNode
}) {
  return (
    <Tooltip label={help} multiline maw={320}>
      <ActionIcon size="sm" variant={on ? 'light' : 'subtle'} color={on ? color : 'gray'} aria-pressed={on} onClick={() => onChange(!on)}>
        {icon}
      </ActionIcon>
    </Tooltip>
  )
}

/** «только подтверждённые» switch; `on` undefined: the field has none. */
function ConfirmedToggle({ on, onChange }: { on?: boolean; onChange: (on: boolean) => void }) {
  if (on === undefined) return null
  return <ModeToggle on={on} onChange={onChange} icon={<IconShieldCheck size={14} />} color="teal" help={CONFIRMED_HELP} />
}

/** A field label with a «не задано» checkbox (and «только подтверждённые»), for text and range filters. */
function MissingLabel({ label, checked, onChange, confirmed, onConfirmed }: {
  label: string
  checked: boolean
  onChange: (on: boolean) => void
  confirmed?: boolean
  onConfirmed: (on: boolean) => void
}) {
  return (
    <Group component="span" gap={6} wrap="nowrap" justify="space-between">
      <span>{label}</span>
      <Group component="span" gap={6} wrap="nowrap">
        <ConfirmedToggle on={confirmed} onChange={onConfirmed} />
        <Checkbox size="xs" label="не задано" styles={{ label: { fontWeight: 400 } }} checked={checked} onChange={(e) => onChange(e.currentTarget.checked)} />
      </Group>
    </Group>
  )
}

const EXCLUDE_HELP = (
  <Text size="sm">
    Скрыть вакансии, у которых есть хотя бы одно из выбранных значений. Навык «Java»: уходят и «Java», и
    «Java, Kotlin»; вакансии без навыков остаются. Со «строго» уходят только вакансии ровно с «Java»; «Java,
    Kotlin» остаётся. Локация «Россия» убирает и все её города.
  </Text>
)

/** A list filter label with «исключить» (and «строго», «только подтверждённые» where the field has them). */
function ListLabel({ label, strict, exclude, confirmed, onStrict, onExclude, onConfirmed }: {
  label: string
  strict?: boolean // undefined: no «строго» (a scalar field)
  exclude: boolean
  confirmed?: boolean // undefined: not metadata
  onStrict: (on: boolean) => void
  onExclude: (on: boolean) => void
  onConfirmed: (on: boolean) => void
}) {
  return (
    <Group component="span" gap={6} wrap="nowrap" justify="space-between">
      <Text span inherit truncate="end" c={exclude ? 'red.5' : undefined} title={exclude ? `${label} — кроме выбранных` : label}>
        {exclude ? `${label} — кроме` : label}
      </Text>
      <Group component="span" gap={2} wrap="nowrap" style={{ flexShrink: 0 }}>
        {strict !== undefined && (
          <ModeToggle on={strict} onChange={onStrict} icon={<IconExclamationMark size={14} />} color="blue"
            help={<Text size="sm"><b>Строго.</b> Только вакансии, у которых ровно выбранные значения и никаких других.</Text>} />
        )}
        <ConfirmedToggle on={confirmed} onChange={onConfirmed} />
        <ModeToggle on={exclude} onChange={onExclude} icon={<IconBan size={14} />} color="red"
          help={<><Text size="sm" fw={700}>Исключить.</Text>{EXCLUDE_HELP}</>} />
      </Group>
    </Group>
  )
}

/** «от … до …» under one label (with the «не задано» checkbox). */
function RangeWrapper({ children, ...wrapper }: InputWrapperProps) {
  return (
    <Input.Wrapper {...wrapper}>
      <Group grow gap="xs" wrap="nowrap">{children}</Group>
    </Input.Wrapper>
  )
}

/** A segmented switch in the grid: labelled and as tall as an input, so the row stays level. */
function SegmentedField({ label, className, ...props }: SegmentedControlProps & { label: string }) {
  return (
    <Input.Wrapper label={label} className={className}>
      <Group h="var(--input-height-sm)" align="center"><SegmentedControl fullWidth size="xs" w="100%" {...props} /></Group>
    </Input.Wrapper>
  )
}

const ENGLISH = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2', 'native'].map((v) => ({ value: v, label: `от ${v}` }))

/** «Ранжировать по»: the profile or a resume variant (spec 011 §6.3). */
/** A variant or a TeX document (spec 020 §5.1) to rank by; none — the profile. */
type Ranked = { rank_by?: number; rank_document?: number }

function RankBy({ value, onChange }: { value: Ranked; onChange: (next: Ranked) => void }) {
  const variants = useCvVariants().data ?? []
  const documents = useCvDocuments().data ?? []
  const profile = useCvProfile().data?.document
  const empty = !!profile && !profile.core_skills.length && !profile.companies.some((c) => c.stack.length)
  if (empty) {
    return <Text size="xs" c="dimmed" maw={180}>Не по чему ранжировать — заполните профиль резюме; пока по дате</Text>
  }
  // A resume that is gone ranks by the profile on the server: show it as the profile.
  const selected = value.rank_document != null && documents.some((d) => d.id === value.rank_document)
    ? `d:${value.rank_document}`
    : value.rank_by != null && variants.some((v) => v.id === value.rank_by)
      ? String(value.rank_by)
      : 'profile'
  return (
    <Select
      w={220}
      title="Ранжировать по"
      value={selected}
      onChange={(v) =>
        onChange(v?.startsWith('d:')
          ? { rank_by: undefined, rank_document: Number(v.slice(2)) }
          : { rank_by: v && v !== 'profile' ? Number(v) : undefined, rank_document: undefined })}
      data={[
        { value: 'profile', label: 'Ранжировать по профилю' },
        { group: 'Резюме', items: variants.map((v) => ({ value: String(v.id), label: v.name })) },
        ...(documents.length ? [{ group: 'TeX-документы', items: documents.map((d) => ({ value: `d:${d.id}`, label: d.name })) }] : []),
      ]}
      allowDeselect={false}
      searchable
    />
  )
}

interface Props {
  filters: FeedFilters
  onChange: (next: FeedFilters) => void
  activeCount: number
  sourceId?: string
  /** The feed's default «Опубликовано с» (spec 014 §3.2): not a filter of its own. */
  defaultFrom?: string
}

export function FiltersPanel({ filters, onChange, activeCount, sourceId, defaultFrom }: Props) {
  // Companies, specializations and skills are found by synonyms too (spec 008 §2.2).
  const companyFilter = useCompanyFilter('id')
  const skillFilter = useSkillFilter()
  const specializationFilter = useSpecializationFilter()
  const [opened, { open, close }] = useDisclosure(false)
  const [q, setQ] = useState(filters.q ?? '')
  const facets = useFacets(sourceId)
  const fv = facets.data?.values ?? {}
  const places = usePlaceIndex()
  const placeCounts = new Map((fv.place ?? []).map(([v, n]) => [placeKey(v), n]))
  const labels = useLabels()
  const catalog = labels.catalog
  // Badges of the active filters; their fields are lit in the open panel (spec §8.2, B59).
  const companyNames = new Map((facets.data?.companies ?? []).map(([id, name]) => [String(id), name]))
  const badges = filterBadges(filters, defaultFrom, { ...labels, company: (id) => companyNames.get(id) ?? id })
  const lit = new Set(badges.map((b) => b.field))
  const hl = (field: string) => (lit.has(field) ? 'va-filter-set' : undefined)

  useEffect(() => setQ(filters.q ?? ''), [filters.q])

  const set = (patch: Partial<FeedFilters>) => onChange({ ...filters, ...patch })
  const missing = filters.missing ?? []
  const withMissing = (field: string, on: boolean) => [...missing.filter((m) => m !== field), ...(on ? [field] : [])]
  const withField = (list: string[], field: string, on: boolean) => [...list.filter((s) => s !== field), ...(on ? [field] : [])]
  const confirmed = filters.confirmed ?? []
  // «только подтверждённые» is for metadata fields only.
  const confirmedOf = (field: string) => (field === 'priority' || field === 'published_at' ? undefined : confirmed.includes(field))
  // Text and range filters: «не задано» replaces the value.
  const missingProps = (label: string, field: string) => ({
    label: (
      <MissingLabel label={label} checked={missing.includes(field)} onChange={(on) => set({ missing: withMissing(field, on) })}
        confirmed={confirmedOf(field)} onConfirmed={(on) => set({ confirmed: withField(confirmed, field, on) })} />
    ),
    labelElement: 'div' as const,
    labelProps: { style: { width: '100%' } },
    className: hl(field),
  })
  // List filters: «не задано» is an item ORed with the selected values.
  const listProps = (key: keyof FeedFilters, data: { value: string; label: string }[], field: string = key) => ({
    data: [NONE_ITEM, ...data],
    value: [...(missing.includes(field) ? [NONE] : []), ...(((filters[key] as unknown[] | undefined) ?? []).map(String))],
    onChange: (v: string[]) => {
      const values = v.filter((x) => x !== NONE)
      set({ [key]: key === 'priority' ? values.map(Number) : values, missing: withMissing(field, v.includes(NONE)) })
    },
  })
  const strict = filters.strict ?? []
  const exclude = filters.exclude ?? []
  // List filter label: «строго» (unless `withStrict` is off) and «исключить».
  const listLabel = (label: string, field: string, withStrict = true) => ({
    label: (
      <ListLabel label={label} strict={withStrict ? strict.includes(field) : undefined} exclude={exclude.includes(field)}
        confirmed={confirmedOf(field)}
        onStrict={(on) => set({ strict: withField(strict, field, on) })}
        onExclude={(on) => set({ exclude: withField(exclude, field, on) })}
        onConfirmed={(on) => set({ confirmed: withField(confirmed, field, on) })} />
    ),
    // Excluded values are red, so the mode shows even when the label is cut.
    styles: exclude.includes(field) ? { pill: { background: 'var(--mantine-color-red-light)', color: 'var(--mantine-color-red-light-color)' } } : undefined,
    labelElement: 'div' as const,
    labelProps: { style: { width: '100%' } },
    className: hl(field),
  })
  const date = (value: string | null) => (value ? new Date(value).toISOString() : undefined)
  const placeFilter = listProps('place', [])
  const reset = () => onChange({ q: filters.q, q_in: filters.q_in, sort: filters.sort, order: filters.order, rank_by: filters.rank_by, rank_document: filters.rank_document, published_from: defaultFrom })
  const count = activeCount ? ` · ${activeCount}` : ''

  return (
    <Paper withBorder p="sm" mb="md">
      {/* The search has a row of its own (B76): nothing next to it can squeeze it. */}
      <TextInput
        size="md"
        placeholder='Поиск: python AND (django OR fastapi) -стажёр'
        leftSection={<IconSearch size={16} />}
        value={q}
        onChange={(e) => setQ(e.currentTarget.value)}
        onKeyDown={(e) => e.key === 'Enter' && set({ q: q || undefined })}
        onBlur={() => q !== (filters.q ?? '') && set({ q: q || undefined })}
        rightSectionWidth={250}
        rightSectionPointerEvents="all"
        rightSection={
          <Group gap="xs" wrap="nowrap">
            {/* Where to search (B73). */}
            <SegmentedControl size="xs" value={filters.q_in ?? 'all'} aria-label="Где искать"
              onChange={(v) => set({ q_in: v === 'all' ? undefined : (v as FeedFilters['q_in']) })}
              data={[
                { value: 'all', label: 'везде' },
                { value: 'title', label: 'заголовок' },
                { value: 'text', label: 'текст' },
              ]} />
            <Tooltip label={QUERY_HELP} multiline w={360} withArrow>
              <IconHelp size={16} style={{ cursor: 'help' }} />
            </Tooltip>
          </Group>
        }
      />
      <Group gap="xs" mt="xs">
        <Select
          w={220}
          value={filters.sort ?? 'match'}
          onChange={(v) => set({ sort: (v as FeedFilters['sort']) ?? undefined })}
          data={[
            { value: 'match', label: 'По совпадению навыков' },
            { value: 'published', label: 'По дате публикации' },
            { value: 'first_seen', label: 'По дате обнаружения' },
            { value: 'relevance', label: 'По релевантности', disabled: !filters.q },
            { value: 'priority', label: 'По приоритету' },
          ]}
          allowDeselect={false}
        />
        <Tooltip label={filters.order === 'asc' ? 'По возрастанию' : 'По убыванию'}>
          <ActionIcon variant="default" size="lg" aria-label="Направление сортировки"
            onClick={() => set({ order: filters.order === 'asc' ? undefined : 'asc' })}>
            {filters.order === 'asc' ? <IconSortAscending size={18} /> : <IconSortDescending size={18} />}
          </ActionIcon>
        </Tooltip>
        {(filters.sort ?? 'match') === 'match' && <RankBy value={{ rank_by: filters.rank_by, rank_document: filters.rank_document }} onChange={set} />}
        <Group gap="xs" ml="auto" wrap="nowrap">
          <SavedFilters />
          <Button variant={opened ? 'light' : 'default'} leftSection={<IconAdjustments size={16} />} onClick={open}>
            Фильтры{count}
          </Button>
          {activeCount > 0 && (
            <Tooltip label="Сбросить фильтры">
              <ActionIcon variant="subtle" size="lg" aria-label="Сбросить фильтры" onClick={reset}>
                <IconX size={18} />
              </ActionIcon>
            </Tooltip>
          )}
        </Group>
      </Group>
      {badges.length > 0 && (
        <Group gap={6} mt="xs">
          {badges.map((b) => (
            <Badge key={b.field} variant="light" size="lg" maw="100%" styles={{ label: { textTransform: 'none', fontWeight: 500 } }}
              rightSection={<CloseButton size="xs" variant="transparent" aria-label={`Сбросить: ${b.label}`} onClick={() => onChange(b.clear(filters))} />}>
              {b.label}
            </Badge>
          ))}
        </Group>
      )}

      {/* The filters live in a drawer (B76): one column, every field shown. */}
      <Drawer.Root opened={opened} onClose={close} position="right" size={500} className="va-filters-drawer">
        <Drawer.Overlay backgroundOpacity={0.12} />
        <Drawer.Content>
          <Drawer.Header>
            <Drawer.Title fw={600} fz="lg">Фильтры{count}</Drawer.Title>
            <Group gap={4} wrap="nowrap">
              {activeCount > 0 && <Button variant="subtle" size="compact-sm" color="gray" onClick={reset}>сбросить</Button>}
              <Tooltip label="Свернуть">
                <ActionIcon variant="subtle" color="gray" size="lg" aria-label="Свернуть фильтры" onClick={close} data-autofocus>
                  <IconLayoutSidebarRightCollapse size={20} />
                </ActionIcon>
              </Tooltip>
            </Group>
          </Drawer.Header>
          <Drawer.Body>
            <Stack gap="sm">
              <MultiSelect {...listLabel('Компания', 'company', false)} searchable limit={100} filter={companyFilter} {...listProps('company', (facets.data?.companies ?? []).map(([id, name, n]) => ({ value: String(id), label: `${name} (${n})` })))} />
              {/* Countries with their cities (spec 022 §4.1): no «строго». */}
              <PlaceSelect {...listLabel('Локация', 'place', false)} index={places} counts={placeCounts} leading={[NONE_ITEM]}
                value={placeFilter.value} onChange={placeFilter.onChange} />
              <MultiSelect {...listLabel('Формат', 'work_format')} {...listProps('work_format', enumOptions('work_format', fv.work_format))} />
              <MultiSelect {...listLabel('Грейд', 'seniority')} {...listProps('seniority', enumOptions('seniority', fv.seniority))} />
              <MultiSelect {...listLabel('Занятость', 'employment')} {...listProps('employment', enumOptions('employment', fv.employment))} />
              <MultiSelect {...listLabel('Специализация', 'specialization')} searchable filter={specializationFilter} {...listProps('specialization', options(fv.specialization))} />
              <MultiSelect {...listLabel('Навыки', 'skills')} searchable filter={skillFilter} {...listProps('skills', options(fv.skills))} />
              <Select {...missingProps('Английский', 'english_level')} disabled={missing.includes('english_level')} clearable data={ENGLISH} value={filters.english_min ?? null} onChange={(v) => set({ english_min: v ?? undefined })} />
              <RangeWrapper {...missingProps('Зарплата', 'salary')}>
                <NumberInput placeholder="от" disabled={missing.includes('salary')} thousandSeparator=" " min={0} value={filters.salary_min ?? ''} onChange={(v) => set({ salary_min: v === '' ? undefined : Number(v) })} />
                <NumberInput placeholder="до" disabled={missing.includes('salary')} thousandSeparator=" " min={0} value={filters.salary_max ?? ''} onChange={(v) => set({ salary_max: v === '' ? undefined : Number(v) })} />
              </RangeWrapper>
              <Select {...missingProps('Валюта', 'salary_currency')} disabled={missing.includes('salary_currency')} clearable data={options(fv.salary_currency)} value={filters.currency ?? null} onChange={(v) => set({ currency: v ?? undefined })} />
              <RangeWrapper {...missingProps('Опыт, лет', 'experience_min')}>
                <NumberInput placeholder="от" disabled={missing.includes('experience_min')} min={0} value={filters.experience_min ?? ''} onChange={(v) => set({ experience_min: v === '' ? undefined : Number(v) })} />
                <NumberInput placeholder="до" disabled={missing.includes('experience_min')} min={0} value={filters.experience_max ?? ''} onChange={(v) => set({ experience_max: v === '' ? undefined : Number(v) })} />
              </RangeWrapper>
              <RangeWrapper {...missingProps('Опубликовано', 'published_at')}>
                <DateInput placeholder="с" disabled={missing.includes('published_at')} clearable valueFormat="DD.MM.YYYY" value={filters.published_from ? new Date(filters.published_from) : null} onChange={(v) => set({ published_from: date(v as string | null) })} />
                <DateInput placeholder="по" disabled={missing.includes('published_at')} clearable valueFormat="DD.MM.YYYY" value={filters.published_to ? new Date(filters.published_to) : null} onChange={(v) => set({ published_to: date(v as string | null) })} />
              </RangeWrapper>
              <DateInput className={hl('expired_on')} label="Истекли в день" description="Без отклика к концу последнего дня" clearable valueFormat="DD.MM.YYYY"
                value={filters.expired_on ?? null} onChange={(v) => set({ expired_on: v ?? undefined })} />
              <MultiSelect {...listLabel('Теги', 'tags')} searchable {...listProps('tags', options(fv.tags))} />
              <MultiSelect {...listLabel('Приоритет', 'priority', false)} {...listProps('priority', (catalog?.priorities ?? []).map((p) => ({ value: String(p.value), label: p.label })))} />
              <SegmentedField
                className={hl('has_contacts')}
                label="Контакты"
                value={filters.has_contacts === undefined ? 'any' : String(filters.has_contacts)}
                onChange={(v) => set({ has_contacts: v === 'any' ? undefined : v === 'true' })}
                data={[
                  { value: 'any', label: 'Все' },
                  { value: 'true', label: 'Есть' },
                  { value: 'false', label: 'Нет' },
                ]}
              />
              <TagsInput
                className={hl('extra')}
                label="Доп. поля"
                description="ключ:значение, напр. hh.schedule:FIVE"
                data={(facets.data?.extra_keys ?? []).map((k) => `${k}:`)}
                value={filters.extra ?? []}
                onChange={(v) => set({ extra: v.filter((x) => x.includes(':') && !x.endsWith(':')) })}
              />
              <SegmentedField
                className={hl('has_application')}
                label="Отклик"
                value={filters.has_application === undefined ? 'any' : String(filters.has_application)}
                onChange={(v) => set({ has_application: v === 'any' ? undefined : v === 'true' })}
                data={[
                  { value: 'any', label: 'Все' },
                  { value: 'true', label: 'Есть' },
                  { value: 'false', label: 'Нет' },
                ]}
              />
              <SegmentedField
                className={hl('applied_to_company')}
                label="Откликался в компанию"
                value={filters.applied_to_company === undefined ? 'any' : String(filters.applied_to_company)}
                onChange={(v) => set({ applied_to_company: v === 'any' ? undefined : v === 'true' })}
                data={[
                  { value: 'any', label: 'Все' },
                  { value: 'true', label: 'Да' },
                  { value: 'false', label: 'Нет' },
                ]}
              />
              <MultiSelect className={hl('stage')} label="Этап" data={catalog?.stages ?? []} value={filters.stage ?? []} onChange={(v) => set({ stage: v })} />
              <MultiSelect className={hl('outcome')} label="Итог" data={[...(catalog?.outcomes ?? []), { value: 'none', label: 'итога нет' }]}
                value={filters.outcome ?? []} onChange={(v) => set({ outcome: v })} />
              <SegmentedField
                className={hl('linked')}
                label="Слинкована"
                value={filters.linked === undefined ? 'any' : String(filters.linked)}
                onChange={(v) => set({ linked: v === 'any' ? undefined : v === 'pending' ? v : v === 'true' })}
                data={[
                  { value: 'any', label: 'Все' },
                  { value: 'true', label: 'Да' },
                  { value: 'false', label: 'Нет' },
                  { value: 'pending', label: 'Подтвердить' },
                ]}
              />
              <SimpleGrid cols={2} spacing="sm" verticalSpacing="xs" pt="sm" className="va-filters-switches">
                <Switch label="Только с ручными правками" checked={!!filters.only_overrides} onChange={(e) => set({ only_overrides: e.currentTarget.checked || undefined })} />
                <Switch label="Показывать скрытые" checked={!!filters.show_hidden} onChange={(e) => set({ show_hidden: e.currentTarget.checked || undefined })} />
                <Switch label="Скрыть архивные" checked={filters.show_archived === false} onChange={(e) => set({ show_archived: e.currentTarget.checked ? false : undefined })} />
                {!sourceId && (
                  <Switch label="Без дедупликации" checked={filters.dedup === false} onChange={(e) => set({ dedup: e.currentTarget.checked ? false : undefined })} />
                )}
              </SimpleGrid>
            </Stack>
          </Drawer.Body>
        </Drawer.Content>
      </Drawer.Root>
    </Paper>
  )
}
