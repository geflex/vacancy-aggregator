import {
  ActionIcon,
  Anchor,
  Button,
  Checkbox,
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
import { IconAdjustments, IconBan, IconCalendar, IconSortAscending, IconSortDescending, IconExclamationMark, IconHelp, IconLayoutSidebarRightCollapse, IconSearch, IconShieldCheck, IconX } from '@tabler/icons-react'
import type { Dispatch, ReactNode, SetStateAction } from 'react'
import { memo, useEffect, useState } from 'react'

import { useCvDocuments, useCvProfile, useCvVariants, useFacets, useLanguageSettings } from '../api/hooks'
import type { FeedFilters, HideReason } from '../api/types'
import { useLabels } from '../lib/applications'
import { useBadgeLabels } from '../lib/badgeLabels'
import { filterBadges } from '../lib/filterBadges'
import { HIDE_REASONS } from '../lib/hideReasons'
import { VALUE_LABELS } from '../lib/format'
import { LANGUAGE_NAMES, languageName } from '../lib/languages'
import { placeKey, usePlaceIndex } from '../lib/places'
import { useSourceLabels } from '../lib/sourceLabels'
import { type ChangeFilters, FilterChip } from './FilterChip'
import { HelpLabel } from './HelpLabel'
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

const EXPIRED_HELP = 'Позиции без отклика, у которых этот день был последним. Смена срока отклика в настройках прошлые дни не пересчитывает (если не отметить «Пересчитать прошлые дни»). Срок увеличили — ещё не истёкшие позиции истекут позже. Срок уменьшили — позиции, уже просроченные по новому сроку, попадут в день изменения.'

const DATES_HELP = <Text size="sm">Точные даты вместо «дней назад».</Text>

function options(values: [string, number][] | undefined, field?: string) {
  return (values ?? []).map(([v, n]) => ({ value: v, label: `${(field && VALUE_LABELS[field]?.[v]) ?? v} (${n})` }))
}

/** Languages met in the feed first, by their counts, then the rest the detector names (spec 030 §6.2). */
function languageOptions(facetValues: [string, number][] | undefined) {
  const counts = new Map(facetValues ?? [])
  const codes = [...new Set([...counts.keys(), ...Object.keys(LANGUAGE_NAMES)])]
  return codes.map((code) => ({ value: code, label: counts.has(code) ? `${languageName(code)} (${counts.get(code)})` : languageName(code) }))
}

/** «Не на разрешённых» (spec 030 §6.2): none of the allowed languages, the language determined. */
function outsideAllowed(f: FeedFilters, allowed: string[]): Partial<FeedFilters> {
  const add = (list: string[] | undefined) => [...(list ?? []).filter((x) => x !== 'language'), 'language']
  return { language: allowed, exclude: add(f.exclude), missing: add(f.missing), strict: f.strict?.filter((x) => x !== 'language') }
}

function enumOptions(field: string, facetValues: [string, number][] | undefined) {
  const counts = new Map(facetValues ?? [])
  return Object.entries(VALUE_LABELS[field] ?? {}).map(([value, label]) => ({
    value,
    label: counts.has(value) ? `${label} (${counts.get(value)})` : label,
  }))
}

/** The feed state as a comparable key: empty values and the key order don't matter. */
function feedKey(f: FeedFilters): string {
  const entries = Object.entries(f).filter(([, v]) => v !== undefined && v !== '' && !(Array.isArray(v) && !v.length))
  return JSON.stringify(entries.sort(([a], [b]) => a.localeCompare(b)))
}

const NONE = '__none__' // «не задано» item of a list filter (spec §8.2)
const NONE_ITEM = { value: NONE, label: 'не задано' }

// The contact filter's items that are modes, not contact values (spec §8.2, #188).
const CONTACT_HAS = '__contact_has__'
const CONTACT_NONE = '__contact_none__'
const CONTACT_EMAIL = '__contact_email__'
const CONTACT_ONLY_EMAIL = '__contact_only_email__'
const CONTACT_OTHER = '__contact_other__'
const CONTACT_MODES = new Set([CONTACT_HAS, CONTACT_NONE, CONTACT_EMAIL, CONTACT_ONLY_EMAIL, CONTACT_OTHER])
const CONTACT_MODE_ITEMS = [
  { value: CONTACT_HAS, label: 'есть' },
  { value: CONTACT_NONE, label: 'нет' },
  { value: CONTACT_EMAIL, label: 'почта' },
  { value: CONTACT_ONLY_EMAIL, label: 'только почта' },
  { value: CONTACT_OTHER, label: 'есть, кроме почты' },
]

/** The contact modes of the filters; at most one, a new one replaces the selected one. */
function contactModes(f: FeedFilters): string[] {
  return [
    ...(f.has_contacts === true ? [CONTACT_HAS] : f.has_contacts === false ? [CONTACT_NONE] : []),
    ...(f.contacts_email === 'only' ? [CONTACT_ONLY_EMAIL]
      : f.contacts_email === 'other' ? [CONTACT_OTHER]
        : f.contacts_email === 'any' ? [CONTACT_EMAIL] : []),
  ]
}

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
    <Tooltip label={help} multiline w={320}>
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
function MissingLabel({ label, checked, onChange, confirmed, onConfirmed, extra }: {
  label: string
  extra?: ReactNode
  checked: boolean
  onChange: (on: boolean) => void
  confirmed?: boolean
  onConfirmed: (on: boolean) => void
}) {
  return (
    <Group component="span" gap={6} wrap="nowrap" justify="space-between">
      <span>{label}</span>
      <Group component="span" gap={6} wrap="nowrap">
        {extra}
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

const SOURCE_EXCLUDE_HELP = (
  <Text size="sm">
    Скрыть позиции, в группе которых есть хотя бы одна вакансия из выбранных источников; одиночная
    вакансия такого источника тоже уходит. Со «строго» уходят только позиции, у которых источники ровно
    выбранные.
  </Text>
)

/** A list filter label with «исключить» (and «строго», «только подтверждённые» where the field has them). */
function ListLabel({ label, strict, exclude, confirmed, excludeHelp, onStrict, onExclude, onConfirmed }: {
  label: string
  strict?: boolean // undefined: no «строго» (a scalar field)
  exclude: boolean
  confirmed?: boolean // undefined: not metadata
  excludeHelp?: ReactNode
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
          help={<><Text size="sm" fw={700}>Исключить.</Text>{excludeHelp ?? EXCLUDE_HELP}</>} />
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

const dateValue = (value: string | null) => (value ? new Date(value).toISOString() : undefined)

type PeriodKeys = {
  from: 'published_from' | 'last_published_from'
  to: 'published_to' | 'last_published_to'
  daysFrom: 'published_days_from' | 'last_published_days_from'
  daysTo: 'published_days_to' | 'last_published_days_to'
}

/** A publication-date filter (spec 048 §6.3): days back by default, exact dates by the label's
 * icon, and «не задано». The same field twice — the first and the last publication. */
function DatePeriodField({ label, field, keys, draft, set, missingProps }: {
  label: string
  field: string
  keys: PeriodKeys
  draft: FeedFilters
  set: (patch: Partial<FeedFilters>) => void
  missingProps: (label: string, field: string, extra?: ReactNode) => {
    label: ReactNode
    labelElement: 'div'
    labelProps: { style: { width: string } }
    className: string | undefined
  }
}) {
  const [datesChosen, setDatesChosen] = useState(false)
  const hasDays = draft[keys.daysFrom] !== undefined || draft[keys.daysTo] !== undefined
  const hasDates = !!draft[keys.from] || !!draft[keys.to]
  if (hasDays && datesChosen) setDatesChosen(false)
  const dateMode = hasDates || (datesChosen && !hasDays)
  const switchPeriod = (toDates: boolean) => {
    setDatesChosen(toDates)
    set({ [keys.from]: undefined, [keys.to]: undefined, [keys.daysFrom]: undefined, [keys.daysTo]: undefined } as Partial<FeedFilters>)
  }
  const props = missingProps(label, field,
    <ModeToggle on={dateMode} onChange={switchPeriod} icon={<IconCalendar size={14} />} color="blue" help={DATES_HELP} />)
  if (dateMode) {
    const fromValue = draft[keys.from]
    const toValue = draft[keys.to]
    return (
      <RangeWrapper {...props}>
        <DateInput placeholder="с" disabled={draft.missing?.includes(field)} clearable valueFormat="DD.MM.YYYY"
          value={fromValue ? new Date(fromValue) : null}
          onChange={(v) => set({ [keys.from]: dateValue(v as string | null) } as Partial<FeedFilters>)} />
        <DateInput placeholder="по" disabled={draft.missing?.includes(field)} clearable valueFormat="DD.MM.YYYY"
          value={toValue ? new Date(toValue) : null}
          onChange={(v) => set({ [keys.to]: dateValue(v as string | null) } as Partial<FeedFilters>)} />
      </RangeWrapper>
    )
  }
  return (
    <RangeWrapper {...props}>
      <NumberInput placeholder="от" suffix=" дн. назад" disabled={draft.missing?.includes(field)} min={0} allowDecimal={false} allowNegative={false}
        value={draft[keys.daysFrom] ?? ''} onChange={(v) => set({ [keys.daysFrom]: v === '' ? undefined : Number(v) } as Partial<FeedFilters>)} />
      <NumberInput placeholder="до" suffix=" дн. назад" disabled={draft.missing?.includes(field)} min={0} allowDecimal={false} allowNegative={false}
        value={draft[keys.daysTo] ?? ''} onChange={(v) => set({ [keys.daysTo]: v === '' ? undefined : Number(v) } as Partial<FeedFilters>)} />
    </RangeWrapper>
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

const MATCH_LABEL = 'Совпадение навыков, %'

function useRanked(value: Ranked) {
  const variants = useCvVariants().data ?? []
  const documents = useCvDocuments().data ?? []
  const profile = useCvProfile().data?.document
  const empty = !!profile && !profile.core_skills.length && !profile.companies.some((c) => c.stack.length)
  const document = value.rank_document != null ? documents.find((d) => d.id === value.rank_document) : undefined
  const variant = value.rank_by != null ? variants.find((v) => v.id === value.rank_by) : undefined
  const by = document ? `по документу «${document.name}»` : variant ? `по варианту «${variant.name}»` : 'по профилю'
  return { variants, documents, empty, by }
}

function RankBy({ value, onChange }: { value: Ranked; onChange: (next: Ranked) => void }) {
  const { variants, documents, empty } = useRanked(value)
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
  /** `push`: a new browser history entry (an explicit action), otherwise the current one is replaced. */
  onChange: ChangeFilters
  activeCount: number
  sourceId?: string
  /** The feed's default period, days back (spec 014 §3.2). */
  defaultDays?: number
}

export function FiltersPanel({ filters, onChange, activeCount, sourceId, defaultDays }: Props) {
  const [opened, { open, close }] = useDisclosure(false)
  const [q, setQ] = useState(filters.q ?? '')
  // The drawer edits a draft, applied with «Применить» (B76). A new feed state (a set applied, the
  // back button) replaces the draft.
  const [draft, setDraft] = useState<FeedFilters>(filters)
  const [base, setBase] = useState(filters)
  if (base !== filters) {
    setBase(filters)
    setDraft(filters)
  }
  const openDrawer = () => (setDraft(filters), open())
  // Badges of the applied filters and the count of the draft ones (spec §8.2, B59).
  const badgeLabels = useBadgeLabels(sourceId)
  const badges = filterBadges(filters, badgeLabels)
  const draftBadges = filterBadges(draft, badgeLabels)

  useEffect(() => setQ(filters.q ?? ''), [filters.q])

  // The toolbar applies at once; the drawer fields change the draft.
  const setNow = (patch: Partial<FeedFilters>, push = false) => onChange({ ...filters, ...patch }, { push })
  // «Сбросить»: everything but the query, sorting and ranking; the period goes back to the default.
  const cleared = (f: FeedFilters): FeedFilters => ({ q: f.q, q_in: f.q_in, sort: f.sort, order: f.order, rank_by: f.rank_by, rank_document: f.rank_document, last_published_days_from: defaultDays })
  const reset = () => onChange(cleared(filters), { push: true })
  // The default period counts as a filter, yet alone it leaves nothing to reset.
  const resettable = (f: FeedFilters) => feedKey(cleared(f)) !== feedKey(f)
  const changed = feedKey(draft) !== feedKey(filters)
  const apply = () => {
    if (changed) onChange(draft, { push: true })
    close()
  }
  const count = activeCount ? ` · ${activeCount}` : ''
  const draftCount = draftBadges.length ? ` · ${draftBadges.length}` : ''

  return (
    <Paper withBorder p="sm" mb="md">
      {/* The search has a row of its own (B76): nothing next to it can squeeze it. */}
      <TextInput
        size="md"
        styles={{ input: { fontSize: 'var(--mantine-font-size-sm)' } }}
        placeholder='Поиск: python AND (django OR fastapi) -стажёр'
        leftSection={<IconSearch size={16} />}
        value={q}
        onChange={(e) => setQ(e.currentTarget.value)}
        onKeyDown={(e) => e.key === 'Enter' && setNow({ q: q || undefined }, true)}
        onBlur={() => q !== (filters.q ?? '') && setNow({ q: q || undefined })}
        rightSectionWidth={224}
        rightSectionPointerEvents="all"
        rightSection={
          <Group gap="xs" wrap="nowrap">
            {/* Where to search (B73). */}
            <SegmentedControl size="xs" value={filters.q_in ?? 'all'} aria-label="Где искать"
              onChange={(v) => setNow(
                // The typed query goes to the URL together with the mode, even unsubmitted (B73).
                { q: q || undefined, q_in: v === 'all' ? undefined : (v as FeedFilters['q_in']) },
                q !== (filters.q ?? ''),
              )}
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
          onChange={(v) => setNow({ sort: (v as FeedFilters['sort']) ?? undefined })}
          data={[
            { value: 'match', label: 'По совпадению навыков' },
            { value: 'published', label: 'По дате первой публикации' },
            { value: 'last_published', label: 'По дате последней публикации' },
            { value: 'first_seen', label: 'По дате обнаружения' },
            { value: 'relevance', label: 'По релевантности', disabled: !filters.q },
            { value: 'priority', label: 'По приоритету' },
          ]}
          allowDeselect={false}
        />
        <Tooltip label={filters.order === 'asc' ? 'По возрастанию' : 'По убыванию'}>
          <ActionIcon variant="default" size="lg" aria-label="Направление сортировки"
            onClick={() => setNow({ order: filters.order === 'asc' ? undefined : 'asc' })}>
            {filters.order === 'asc' ? <IconSortAscending size={18} /> : <IconSortDescending size={18} />}
          </ActionIcon>
        </Tooltip>
        {(filters.sort ?? 'match') === 'match' && <RankBy value={{ rank_by: filters.rank_by, rank_document: filters.rank_document }} onChange={setNow} />}
        <Group gap="xs" ml="auto" wrap="nowrap">
          <SavedFilters />
          <Button variant={opened ? 'light' : 'default'} leftSection={<IconAdjustments size={16} />} onClick={openDrawer}>
            Фильтры{count}
          </Button>
          {resettable(filters) && (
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
            <FilterChip key={b.field} badge={b} filters={filters} onChange={onChange} />
          ))}
        </Group>
      )}

      {/* The filters live in a drawer (B76): one column, every field shown. It stays mounted, its
          fields don't depend on `opened`, so opening and closing don't render them (B62). */}
      <Drawer.Root opened={opened} onClose={close} position="right" size={500} className="va-filters-drawer" keepMounted>
        <Drawer.Overlay backgroundOpacity={0.12} />
        <Drawer.Content>
          <Drawer.Header>
            <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
              <Drawer.Title fw={600} fz="lg" style={{ whiteSpace: 'nowrap' }}>Фильтры{draftCount}</Drawer.Title>
              <SavedFilters />
            </Group>
            <Group gap={4} wrap="nowrap">
              <Tooltip label="Свернуть">
                <ActionIcon variant="subtle" color="gray" size="lg" aria-label="Свернуть фильтры" onClick={close} data-autofocus>
                  <IconLayoutSidebarRightCollapse size={20} />
                </ActionIcon>
              </Tooltip>
            </Group>
          </Drawer.Header>
          {/* Ctrl+Enter applies, as in the dialogs with a form (§8). */}
          <Drawer.Body onKeyDownCapture={(e) => e.key === 'Enter' && (e.ctrlKey || e.metaKey) && (e.preventDefault(), apply())}>
            <DrawerFields draft={draft} setDraft={setDraft} sourceId={sourceId} />
            <Group className="va-filters-footer" justify="flex-end" gap="xs">
              <Button variant="default" onClick={() => setDraft(cleared(draft))} disabled={!resettable(draft)}>Сбросить</Button>
              <Tooltip label="Ctrl+Enter">
                <Button onClick={apply} disabled={!changed}>Применить</Button>
              </Tooltip>
            </Group>
          </Drawer.Body>
        </Drawer.Content>
      </Drawer.Root>
    </Paper>
  )
}

/** The drawer fields: they depend on the draft only, so the toolbar and the drawer opening don't
 * render them again (B62). */
const DrawerFields = memo(function DrawerFields({ draft, setDraft, sourceId }: {
  draft: FeedFilters
  setDraft: Dispatch<SetStateAction<FeedFilters>>
  sourceId?: string
}) {
  // Companies, specializations and skills are found by synonyms too (spec 008 §2.2).
  const companyFilter = useCompanyFilter('id')
  const skillFilter = useSkillFilter()
  const specializationFilter = useSpecializationFilter()
  const facets = useFacets(sourceId)
  const fv = facets.data?.values ?? {}
  const places = usePlaceIndex()
  const placeCounts = new Map((fv.place ?? []).map(([v, n]) => [placeKey(v), n]))
  const catalog = useLabels().catalog
  const language = useLanguageSettings()
  const sources = useSourceLabels()
  // The fields set in the draft are lit (spec §8.2, B59).
  const badgeLabels = useBadgeLabels(sourceId)
  const lit = new Set(filterBadges(draft, badgeLabels).map((b) => b.field))
  const hl = (field: string) => (lit.has(field) ? 'va-filter-set' : undefined)
  const set = (patch: Partial<FeedFilters>) => setDraft((d) => ({ ...d, ...patch }))
  const missing = draft.missing ?? []
  const withMissing = (field: string, on: boolean) => [...missing.filter((m) => m !== field), ...(on ? [field] : [])]
  const withField = (list: string[], field: string, on: boolean) => [...list.filter((s) => s !== field), ...(on ? [field] : [])]
  const confirmed = draft.confirmed ?? []
  // «только подтверждённые» is for metadata fields only.
  const confirmedOf = (field: string) => (field === 'priority' || field === 'published_at' || field === 'last_published_at' || field === 'match' || field === 'contacts' ? undefined : confirmed.includes(field))
  // Text and range draft: «не задано» replaces the value.
  const missingProps = (label: string, field: string, extra?: ReactNode) => ({
    label: (
      <MissingLabel label={label} extra={extra} checked={missing.includes(field)} onChange={(on) => set({ missing: withMissing(field, on) })}
        confirmed={confirmedOf(field)} onConfirmed={(on) => set({ confirmed: withField(confirmed, field, on) })} />
    ),
    labelElement: 'div' as const,
    labelProps: { style: { width: '100%' } },
    className: hl(field),
  })
  // List draft: «не задано» is an item ORed with the selected values.
  const listProps = (key: keyof FeedFilters, data: { value: string; label: string }[], field: string = key) => ({
    data: [NONE_ITEM, ...data],
    value: [...(missing.includes(field) ? [NONE] : []), ...(((draft[key] as unknown[] | undefined) ?? []).map(String))],
    onChange: (v: string[]) => {
      const values = v.filter((x) => x !== NONE)
      set({ [key]: key === 'priority' ? values.map(Number) : values, missing: withMissing(field, v.includes(NONE)) })
    },
  })
  const strict = draft.strict ?? []
  const exclude = draft.exclude ?? []
  // List filter label: «строго» (unless `withStrict` is off) and «исключить»; «только
  // подтверждённые» — only where the field has confirmed values (`withConfirmed` is off for sources).
  const listLabel = (label: string, field: string, withStrict = true, withConfirmed = true, excludeHelp?: ReactNode) => ({
    label: (
      <ListLabel label={label} strict={withStrict ? strict.includes(field) : undefined} exclude={exclude.includes(field)}
        confirmed={withConfirmed ? confirmedOf(field) : undefined} excludeHelp={excludeHelp}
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
  const ranked = useRanked(draft)
  const matchOff = ranked.empty || missing.includes('match')
  const placeFilter = listProps('place', [])
  const salaryProps = {
    ...missingProps('Зарплата', 'salary'),
    label: (
      <MissingLabel label="Зарплата" checked={missing.includes('salary')} onChange={(on) => set({ missing: withMissing('salary', on) })}
        confirmed={confirmed.includes('salary')}
        onConfirmed={(on) => set({ confirmed: withField(withField(confirmed, 'salary', on), 'salary_currency', on) })} />
    ),
  }
  return (
    <Stack gap={8}>
      <MultiSelect {...listLabel('Компания', 'company', false)} searchable limit={100} filter={companyFilter} {...listProps('company', (facets.data?.companies ?? []).map(([id, name, n]) => ({ value: String(id), label: `${name} (${n})` })))} />
      {/* Countries with their cities (spec 022 §4.1): no «строго». */}
      <PlaceSelect {...listLabel('Локация', 'place', false)} index={places} counts={placeCounts} leading={[NONE_ITEM]}
        value={placeFilter.value} onChange={placeFilter.onChange} />
      <MultiSelect {...listLabel('Формат', 'work_format')} {...listProps('work_format', enumOptions('work_format', fv.work_format))} />
      <MultiSelect {...listLabel('Страна удалёнки', 'remote_country', false)} searchable {...listProps('remote_country', options(fv.remote_country))} />
      <MultiSelect {...listLabel('Грейд', 'seniority')} {...listProps('seniority', enumOptions('seniority', fv.seniority))} />
      <MultiSelect {...listLabel('Занятость', 'employment')} {...listProps('employment', enumOptions('employment', fv.employment))} />
      <MultiSelect {...listLabel('Специализация', 'specialization')} searchable filter={specializationFilter} {...listProps('specialization', options(fv.specialization))} />
      <MultiSelect {...listLabel('Навыки', 'skills')} searchable limit={100} filter={skillFilter} {...listProps('skills', options(fv.skills))} />
      <RangeWrapper {...(ranked.empty ? { label: MATCH_LABEL, className: hl('match') } : missingProps(MATCH_LABEL, 'match'))}
        description={ranked.empty ? 'Заполните профиль резюме' : `Считается ${ranked.by}`}>
        <NumberInput placeholder="от" disabled={matchOff} min={0} max={100} allowDecimal={false} allowNegative={false} clampBehavior="strict" value={draft.match_min ?? ''} onChange={(v) => set({ match_min: v === '' ? undefined : Number(v) })} />
        <NumberInput placeholder="до" disabled={matchOff} min={0} max={100} allowDecimal={false} allowNegative={false} clampBehavior="strict" value={draft.match_max ?? ''} onChange={(v) => set({ match_max: v === '' ? undefined : Number(v) })} />
      </RangeWrapper>
      <Select {...missingProps('Английский', 'english_level')} disabled={missing.includes('english_level')} clearable data={ENGLISH} value={draft.english_min ?? null} onChange={(v) => set({ english_min: v ?? undefined })} />
      {/* The currency shares the salary row (B76): its «не задано» is an item of the list,
          «только подтверждённые» of the salary covers it too. */}
      <Input.Wrapper {...salaryProps}>
        <Group gap="xs" wrap="nowrap">
          <NumberInput flex={1} placeholder="от" disabled={missing.includes('salary')} thousandSeparator=" " min={0} value={draft.salary_min ?? ''} onChange={(v) => set({ salary_min: v === '' ? undefined : Number(v) })} />
          <NumberInput flex={1} placeholder="до" disabled={missing.includes('salary')} thousandSeparator=" " min={0} value={draft.salary_max ?? ''} onChange={(v) => set({ salary_max: v === '' ? undefined : Number(v) })} />
          <Select w={140} placeholder="валюта" aria-label="Валюта" clearable data={[NONE_ITEM, ...options(fv.salary_currency)]}
            className={hl('salary_currency')}
            value={missing.includes('salary_currency') ? NONE : (draft.currency ?? null)}
            onChange={(v) => set({ currency: v && v !== NONE ? v : undefined, missing: withMissing('salary_currency', v === NONE) })} />
        </Group>
      </Input.Wrapper>
      <RangeWrapper {...missingProps('Опыт, лет', 'experience_min')}>
        <NumberInput placeholder="от" disabled={missing.includes('experience_min')} min={0} value={draft.experience_min ?? ''} onChange={(v) => set({ experience_min: v === '' ? undefined : Number(v) })} />
        <NumberInput placeholder="до" disabled={missing.includes('experience_min')} min={0} value={draft.experience_max ?? ''} onChange={(v) => set({ experience_max: v === '' ? undefined : Number(v) })} />
      </RangeWrapper>
      <DatePeriodField label="Первая публикация" field="published_at" draft={draft} set={set} missingProps={missingProps}
        keys={{ from: 'published_from', to: 'published_to', daysFrom: 'published_days_from', daysTo: 'published_days_to' }} />
      <DatePeriodField label="Последняя публикация" field="last_published_at" draft={draft} set={set} missingProps={missingProps}
        keys={{ from: 'last_published_from', to: 'last_published_to', daysFrom: 'last_published_days_from', daysTo: 'last_published_days_to' }} />
      <DateInput className={hl('expired_on')} label={<HelpLabel label="Истекли в день" help={EXPIRED_HELP} />} description="Без отклика к концу последнего дня" clearable valueFormat="DD.MM.YYYY"
        value={draft.expired_on ?? null} onChange={(v) => set({ expired_on: v ?? undefined })} />
      <MultiSelect {...listLabel('Теги', 'tags')} searchable limit={100} {...listProps('tags', options(fv.tags))} />
      <MultiSelect {...listLabel('Приоритет', 'priority', false)} {...listProps('priority', (catalog?.priorities ?? []).map((p) => ({ value: String(p.value), label: p.label })))} />
      {/* Contact values and modes: «только почта» + «исключить» hides e-mail-only positions,
          «есть, кроме почты» keeps the ones with a non-e-mail contact (§8.2, #188, #208). */}
      <MultiSelect
        {...listLabel('Контакты', 'contacts', false)}
        description="«Только почта» — почта и никаких других способов связи; «есть, кроме почты» — контакты есть и среди них не только почта"
        searchable
        limit={100}
        data={[...CONTACT_MODE_ITEMS, ...options(fv.contacts)]}
        value={[...contactModes(draft), ...(draft.contacts ?? [])]}
        onChange={(v) => {
          // One mode at a time: a new one replaces the selected one; values are independent.
          const current = contactModes(draft)
          const mode = v.find((x) => CONTACT_MODES.has(x) && !current.includes(x)) ?? v.find((x) => CONTACT_MODES.has(x))
          const values = v.filter((x) => !CONTACT_MODES.has(x))
          set({
            contacts: values.length ? values : undefined,
            has_contacts: mode === CONTACT_HAS ? true : mode === CONTACT_NONE ? false : undefined,
            contacts_email: mode === CONTACT_EMAIL ? 'any'
              : mode === CONTACT_ONLY_EMAIL ? 'only'
                : mode === CONTACT_OTHER ? 'other' : undefined,
          })
        }}
      />
      <TagsInput
        className={hl('extra')}
        label="Доп. поля"
        description="ключ:значение, напр. hh.schedule:FIVE"
        data={(facets.data?.extra_keys ?? []).map((k) => `${k}:`)}
        value={draft.extra ?? []}
        onChange={(v) => set({ extra: v.filter((x) => x.includes(':') && !x.endsWith(':')) })}
      />
      <SegmentedField
        className={hl('has_application')}
        label="Отклик"
        value={draft.has_application === undefined ? 'any' : String(draft.has_application)}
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
        value={draft.applied_to_company === undefined ? 'any' : String(draft.applied_to_company)}
        onChange={(v) => set({ applied_to_company: v === 'any' ? undefined : v === 'true' })}
        data={[
          { value: 'any', label: 'Все' },
          { value: 'true', label: 'Да' },
          { value: 'false', label: 'Нет' },
        ]}
      />
      <MultiSelect className={hl('stage')} label="Этап" data={catalog?.stages ?? []} value={draft.stage ?? []} onChange={(v) => set({ stage: v })} />
      <MultiSelect className={hl('outcome')} label="Итог" data={[...(catalog?.outcomes ?? []), { value: 'none', label: 'итога нет' }]}
        value={draft.outcome ?? []} onChange={(v) => set({ outcome: v })} />
      <SegmentedField
        className={hl('linked')}
        label="Слинкована"
        value={draft.linked === undefined ? 'any' : String(draft.linked)}
        onChange={(v) => set({ linked: v === 'any' ? undefined : v === 'pending' ? v : v === 'true' })}
        data={[
          { value: 'any', label: 'Все' },
          { value: 'true', label: 'Да' },
          { value: 'false', label: 'Нет' },
          { value: 'pending', label: 'Подтвердить' },
        ]}
      />
      {/* Sources of any vacancy of the position (spec §8.2, #229): a string list with
          suggestions, the URL keeps source ids. */}
      <TagsInput
        {...listLabel('Источник позиции', 'group_source', true, false, SOURCE_EXCLUDE_HELP)}
        description="Источники вакансий группы; «строго» — ровно эти, «исключить» — ни одного из них"
        placeholder="начните вводить название источника"
        data={sources.labels}
        value={(draft.group_source ?? []).map(sources.label)}
        onChange={(values) => {
          const ids = [...new Set(values.map((v) => sources.id(v)).filter((v): v is string => !!v))]
          set({ group_source: ids.length ? ids : undefined })
        }}
      />
      {/* Spec 029 §6: which positions by hiding, notes, hiding reasons. */}
      <SegmentedField
        className={hl('visibility')}
        label="Видимость"
        value={draft.visibility ?? 'visible'}
        onChange={(v) => set({ visibility: v === 'visible' ? undefined : (v as 'hidden' | 'all') })}
        data={[
          { value: 'visible', label: 'Видна' },
          { value: 'hidden', label: 'Скрыта' },
          { value: 'all', label: 'Все' },
        ]}
      />
      <SegmentedField
        className={hl('notes')}
        label="Заметки"
        value={draft.notes ?? 'any'}
        onChange={(v) => set({ notes: v === 'any' ? undefined : (v as 'has' | 'none') })}
        data={[
          { value: 'any', label: 'Все' },
          { value: 'has', label: 'Есть' },
          { value: 'none', label: 'Нет' },
        ]}
      />
      <MultiSelect className={hl('hide_reasons')} label="Причины скрытия" data={HIDE_REASONS.map((r) => ({ value: r.key, label: r.label }))}
        value={draft.hide_reasons ?? []} onChange={(v) => set({ hide_reasons: v.length ? (v as HideReason[]) : undefined })} />
      {/* Last of the fields: with auto-hiding rarely needed (spec 030 §6.2). */}
      <MultiSelect {...listLabel('Язык вакансии', 'language')} searchable {...listProps('language', languageOptions(fv.language))}
        description={
          <Anchor component="button" type="button" size="xs" onClick={() => set(outsideAllowed(draft, language.allowed))}>
            Не на разрешённых ({language.allowed.join(', ')})
          </Anchor>
        } />
      <SimpleGrid cols={2} spacing="sm" verticalSpacing="xs" pt="sm" className="va-filters-switches">
        <Switch label="Только с ручными правками" checked={!!draft.only_overrides} onChange={(e) => set({ only_overrides: e.currentTarget.checked || undefined })} />
        <Switch label="Редактировалась работодателем" checked={!!draft.edited} onChange={(e) => set({ edited: e.currentTarget.checked || undefined })} />
        <Switch label="Вернулась после скрытия" checked={!!draft.returned} onChange={(e) => set({ returned: e.currentTarget.checked || undefined })} />
        <Switch label="Скрыта автоматически" checked={!!draft.hidden_auto} onChange={(e) => set({ hidden_auto: e.currentTarget.checked || undefined })} />
        {/* Hidden by default (spec 001 §8.2). */}
        <Switch label="Показывать архивные" checked={!!draft.show_archived} onChange={(e) => set({ show_archived: e.currentTarget.checked || undefined })} />
        <Switch label="Показывать с итогом" checked={!!draft.show_outcome} onChange={(e) => set({ show_outcome: e.currentTarget.checked || undefined })} />
        {!sourceId && (
          <Switch label="Без дедупликации" checked={draft.dedup === false} onChange={(e) => set({ dedup: e.currentTarget.checked ? false : undefined })} />
        )}
      </SimpleGrid>
    </Stack>
  )
})
