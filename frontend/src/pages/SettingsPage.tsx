import {
  Alert,
  Anchor,
  Box,
  Button,
  Card,
  Center,
  Checkbox,
  Group,
  Input,
  Loader,
  MultiSelect,
  NumberInput,
  Pagination,
  SegmentedControl,
  Select,
  SimpleGrid,
  Slider,
  Stack,
  Switch,
  Table,
  Tabs,
  TagsInput,
  Text,
  TextInput,
  Title,
  useComputedColorScheme,
} from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { yaml } from '@codemirror/lang-yaml'
import CodeMirror from '@uiw/react-codemirror'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router'

import { api, toQuery } from '../api/client'
import {
  useDedupStatus, useExclusions, useFacets, useInvalidateVacancies, useSaveSettings, useSaveYamlFile, useSavedFilters, useSettings, useSources, useYamlFiles,
} from '../api/hooks'
import type { SettingsDocument, YamlFile } from '../api/types'
import { HelpLabel } from '../components/HelpLabel'
import { HIDE_REASONS, type HidingSettings } from '../lib/hideReasons'
import { LANGUAGE_DEFAULTS, LANGUAGE_NAMES, languageName, type LanguageMode, type VacancyLanguageSettings } from '../lib/languages'
import { PageHeader } from '../components/PageHeader'
import { DelayInput, SaveButtons, SaveErrors, Sticky, SwitchField } from '../components/SettingsForm'
import { NotificationsTab } from '../components/NotificationsTab'
import { SkillsTab } from '../components/SkillsTab'
import { CompaniesTab } from '../components/CompaniesTab'
import { PlacesTab } from '../components/PlacesTab'
import { SpecializationsTab } from '../components/SpecializationsTab'
import { LlmTab } from '../components/llm/LlmTab'
import { ChatTab } from '../components/chat/ChatTab'
import { FeedReviewSettings } from '../components/chat/FeedReviewSettings'
import { PromptsTab } from '../components/prompts/PromptsTab'
import { formatDate } from '../lib/format'
import { type Doc, setPath } from '../lib/settings'
import { useLeaveGuard } from '../lib/unsaved'
import { QueryStatus } from '../components/QueryStatus'

const DEADLINE_HELP = 'Действует с дня изменения, прошлые дни статистики и фильтра «Истекли в день» не пересчитываются. Увеличили — ещё не истёкшие позиции истекут позже, уже истёкшие останутся в своих днях. Уменьшили — позиции, уже просроченные по новому сроку, попадут в «Истекло без отклика» и в фильтр за день изменения. Период ленты по умолчанию и сроки на карточках сразу считаются по новому значению. С галочкой «Пересчитать прошлые дни» статистика считается так, будто новый срок действовал всегда.'
const GOAL_HELP = 'Действует с дня изменения: у прошлых дней в статистике остаётся цель, действовавшая тогда.'

/** Auto-linking settings (spec 004 §3.1) with a preview by the stored pairs and the recomputation status. */
function AutoLinkSettings({ dedup, set }: { dedup: Doc; set: (path: string, value: unknown, keepNull?: boolean) => void }) {
  const off = dedup.auto_link_threshold === null
  const threshold: number = dedup.auto_link_threshold ?? 0.7
  const sameCompany: boolean = dedup.auto_link_same_company_only ?? false
  const [debounced] = useDebouncedValue(threshold, 300)
  const preview = useQuery({
    queryKey: ['dedup-preview', debounced, sameCompany],
    queryFn: () => api<{ vacancies: number }>(`/dedup/preview${toQuery({ threshold: debounced, same_company_only: sameCompany })}`),
    enabled: !off,
  })
  const status = useDedupStatus().data
  return (
    <Stack gap="xs">
      <Group justify="space-between">
        <Text size="sm" fw={500}>Автолинковка: {off ? 'выключена' : `от ${Math.round(threshold * 100)}%`}</Text>
        <Switch size="xs" label="Включена" checked={!off}
          onChange={(e) => set('dedup.auto_link_threshold', e.currentTarget.checked ? undefined : null, true)} />
      </Group>
      <Slider min={dedup.similarity_threshold ?? 0.6} max={1} step={0.01} value={threshold} disabled={off}
        onChange={(v) => set('dedup.auto_link_threshold', v)} label={(v) => `${Math.round(v * 100)}%`} />
      <Checkbox size="xs" label="Только если компании не различаются" disabled={off} checked={sameCompany}
        onChange={(e) => set('dedup.auto_link_same_company_only', e.currentTarget.checked || undefined)} />
      <Text size="xs" c="dimmed">
        Слинкованные автоматически ждут подтверждения; вакансии без описания не линкуются.
        {!off && preview.data && ` При этом пороге слинкуется ещё вакансий: ${preview.data.vacancies}.`}
        {status && status.stale > 0 && ` Пересчёт похожих: ${status.total - status.stale} из ${status.total}.`}
      </Text>
    </Stack>
  )
}

const TIME_ZONES = Intl.supportedValuesOf('timeZone')

function GeneralTab({ doc, setDoc, deadlineChanged, recalculate, setRecalculate }: {
  doc: Doc
  setDoc: (d: Doc) => void
  deadlineChanged: boolean
  recalculate: boolean
  setRecalculate: (on: boolean) => void
}) {
  const set = (path: string, value: unknown, keepNull = false) => setDoc(setPath(doc, path.split('.'), value, keepNull))
  const sets = useSavedFilters()
  const collection = doc.collection ?? {}
  const selected: number[] = collection.recheck_sets ?? []
  const saved = sets.data ?? []
  const setOptions = [
    ...saved.map((s) => ({ value: String(s.id), label: s.name })),
    ...selected.filter((id) => !saved.some((s) => s.id === id))
      .map((id) => ({ value: String(id), label: `#${id} — набор удалён` })),
  ]
  return (
    <Stack>
      <Card withBorder>
        <Title order={5} mb="sm">Ключевые слова</Title>
        <SimpleGrid cols={{ base: 1, md: 2 }}>
          <TagsInput label="Искать" description="Вакансия сохраняется, если есть хотя бы одно слово или фраза (с учётом словоформ)"
            value={doc.keywords ?? []} onChange={(v) => set('keywords', v)} />
          <TagsInput label="Исключать" description="Вакансии с этими словами не сохраняются"
            value={doc.exclude_keywords ?? []} onChange={(v) => set('exclude_keywords', v)} />
        </SimpleGrid>
      </Card>
      <LanguageSettingsCard language={(doc.vacancy_language ?? {}) as VacancyLanguageSettings} set={set} />
      <Card withBorder>
        <Title order={5} mb="sm">Сбор</Title>
        <SimpleGrid cols={{ base: 1, md: 4 }}>
          <TextInput label="Расписание по умолчанию" description="интервал (2h) от начала прошлого прогона или cron" placeholder="2h"
            value={doc.default_schedule ?? ''} onChange={(e) => set('default_schedule', e.currentTarget.value)} />
          <TextInput label="Разброс запуска" description="± случайно к каждому запуску: 20m" placeholder="нет"
            value={doc.schedule_jitter ?? ''} onChange={(e) => set('schedule_jitter', e.currentTarget.value)} />
          <TextInput label="Не собирать вакансии старше" description="на всех прогонах: 7d, 30d; период ленты — срок отклика" placeholder="30d"
            value={doc.max_age ?? ''} onChange={(e) => set('max_age', e.currentTarget.value)} />
          <NumberInput label="Макс. вакансий в первом прогоне" placeholder="500" min={1} value={doc.initial_max_items ?? ''}
            onChange={(v) => set('initial_max_items', v === '' ? undefined : Number(v))} />
          <NumberInput label="Параллельных источников" placeholder="2" min={1} max={8} value={doc.worker?.concurrency ?? ''}
            onChange={(v) => set('worker.concurrency', v === '' ? undefined : Number(v))} />
        </SimpleGrid>
        <SwitchField mt="sm" label="Автоматический сбор по расписанию" checked={collection.scheduled !== false}
          onChange={(e) => set('collection.scheduled', e.currentTarget.checked ? undefined : false)} />
        <Text size="xs" c="dimmed" mb="sm">
          Выключает только фоновые прогоны по расписанию. Ручной запуск источника, «Обновить» и добавление по ссылке работают.
        </Text>
        <SimpleGrid cols={{ base: 1, md: 3 }}>
          <TextInput label="Интервал перепроверки" description="как часто открывать одну вакансию заново: 12h, 1d" placeholder="1d"
            value={(collection.recheck_interval as string) ?? ''} onChange={(e) => set('collection.recheck_interval', e.currentTarget.value)} />
          <NumberInput label="Считать архивом после, прогонов" description="недоступна подряд; явный архив закрывает сразу" placeholder="3" min={1}
            value={(collection.archive_misses as number) ?? ''} onChange={(v) => set('collection.archive_misses', v === '' ? undefined : Number(v))} />
          <MultiSelect label="Перепроверять наборы" description="вакансии из сохранённых наборов ленты" placeholder={sets.data?.length ? 'не перепроверять' : 'наборов нет — сохраните в ленте'}
            data={setOptions} disabled={!sets.data && !selected.length} value={selected.map(String)}
            onChange={(v) => set('collection.recheck_sets', v.map(Number))} />
        </SimpleGrid>
        <Text size="xs" c="dimmed" mt="xs">
          Перепроверка открывает страницы выбранных вакансий по одной, не чаще интервала: это давление на площадки и время прогона.
          Скрытые с причинами перепроверяются и без наборов. Пустой выбор — не перепроверять по наборам.
        </Text>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Отклики</Title>
        <SimpleGrid cols={{ base: 1, md: 4 }}>
          <NumberInput label={<HelpLabel label="Срок отклика, дней" help={DEADLINE_HELP} />} description="после публикации; он же период ленты по умолчанию" placeholder="7" min={1} max={365}
            value={doc.applications?.deadline_days ?? ''} onChange={(v) => set('applications.deadline_days', v === '' ? undefined : Number(v))} />
          <NumberInput label="Подсвечивать за, дней" description="до последнего дня; 0 — только в последний день" placeholder="1" min={0} max={365}
            value={doc.applications?.deadline_warn_days ?? ''} onChange={(v) => set('applications.deadline_warn_days', v === '' ? undefined : Number(v))} />
          <NumberInput label={<HelpLabel label="Цель: откликов в день" help={GOAL_HELP} />} description="0 — без цели" placeholder="0" min={0} max={1000}
            value={doc.applications?.daily_goal ?? ''} onChange={(v) => set('applications.daily_goal', v === '' ? undefined : Number(v))} />
          <Select label="Часовой пояс" description="для дней срока, цели и статистики" placeholder="Europe/Moscow" searchable clearable
            data={TIME_ZONES} value={doc.timezone ?? null} onChange={(v) => set('timezone', v ?? undefined)} />
        </SimpleGrid>
        {deadlineChanged && (
          <Checkbox mt="sm" label="Пересчитать прошлые дни" checked={recalculate} onChange={(e) => setRecalculate(e.currentTarget.checked)}
            description="Статистика и фильтр «Истекли в день» будут считаться так, будто новый срок действовал всегда: вакансии, ещё открытые по нему, перестанут быть истёкшими. Прежние значения срока забудутся." />
        )}
      </Card>
      <Card withBorder>
        <Title order={5}>Темп сбора</Title>
        <Text size="sm" c="dimmed" mb="sm">
          Бережная нагрузка на площадки. При ответах 429/503 пауза автоматически удваивается, после третьего —
          прогон прерывается с ошибкой.
        </Text>
        <SimpleGrid cols={{ base: 1, md: 3 }}>
          <DelayInput value={doc.request_delay} placeholder={[1.5, 4]} onChange={(v) => set('request_delay', v)} />
          <NumberInput label="Макс. новых вакансий за прогон" description="лимит отсекает самые старые" placeholder="300" min={1}
            value={doc.max_items_per_run ?? ''} onChange={(v) => set('max_items_per_run', v === '' ? undefined : Number(v))} />
          <SwitchField label="Блокировать счётчики аналитики" checked={doc.block_resources ?? false}
            onChange={(e) => set('block_resources', e.currentTarget.checked ? true : undefined)} />
        </SimpleGrid>
      </Card>
      <Card withBorder>
        <Title order={5} mb="sm">Дедупликация</Title>
        <SimpleGrid cols={{ base: 1, md: 2 }}>
          <div>
            <Text size="sm" fw={500}>Порог похожести: {Math.round((doc.dedup?.similarity_threshold ?? 0.6) * 100)}%</Text>
            <Slider mt="xs" min={0.1} max={1} step={0.05} value={doc.dedup?.similarity_threshold ?? 0.6}
              onChange={(v) => set('dedup.similarity_threshold', v)} label={(v) => `${Math.round(v * 100)}%`} />
          </div>
          <NumberInput label="Сколько похожих показывать" placeholder="20" min={1} max={200} value={doc.dedup?.max_candidates ?? ''}
            onChange={(v) => set('dedup.max_candidates', v === '' ? undefined : Number(v))} />
          <div>
            <Text size="sm" fw={500}>Порог похожести по навыкам: {Math.round((doc.dedup?.skills_threshold ?? 0.6) * 100)}%</Text>
            <Slider mt="xs" min={0} max={1} step={0.05} value={doc.dedup?.skills_threshold ?? 0.6}
              onChange={(v) => set('dedup.skills_threshold', v)} label={(v) => `${Math.round(v * 100)}%`} />
          </div>
          <Stack gap="xs">
            <Checkbox size="xs" label="Не показывать другой грейд в дублях по навыкам"
              checked={doc.dedup?.skills_exclude_other_grade ?? false}
              onChange={(e) => set('dedup.skills_exclude_other_grade', e.currentTarget.checked || undefined)} />
            <Checkbox size="xs" label="Не показывать другую роль в дублях по навыкам"
              checked={doc.dedup?.skills_exclude_other_role ?? false}
              onChange={(e) => set('dedup.skills_exclude_other_role', e.currentTarget.checked || undefined)} />
          </Stack>
          <AutoLinkSettings dedup={doc.dedup ?? {}} set={set} />
        </SimpleGrid>
      </Card>
      <HidingSettingsCard hiding={(doc.hiding ?? {}) as HidingSettings} set={set} />
    </Stack>
  )
}

const RETURN_MODES = [
  { value: 'better', label: 'только если стало лучше' },
  { value: 'any', label: 'при любом изменении' },
  { value: 'off', label: 'не возвращать' },
]
const RETURN_HELP = 'Скрытая позиция с причиной возвращается в ленту, когда работодатель меняет то, из-за чего она скрыта. '
  + '«Лучше» — выросла зарплата, снизились требования к опыту или английскому, появилась удалёнка, '
  + 'появился разрешённый язык вакансии; '
  + 'для грейда, стека, локации, занятости и текста — любое изменение.'

const LANGUAGE_MODES: { value: LanguageMode; label: string; help: string }[] = [
  { value: 'off', label: 'Выкл', help: 'Язык вакансии не определяется.' },
  { value: 'detect', label: 'Определять', help: 'Язык определяется и виден в карточке и фильтрах; вакансии не скрываются.' },
  { value: 'hide', label: 'Скрывать', help: 'Новая вакансия не на разрешённом языке сохраняется скрытой с причиной «Язык вакансии». Вернётся, если работодатель добавит разрешённый язык.' },
  { value: 'delete', label: 'Удалять', help: 'Новая вакансия не на разрешённом языке не сохраняется: она попадает в «Исключённые вакансии» с причиной «Язык», вернуть её можно оттуда.' },
]
const LANGUAGE_HELP = 'Язык, на котором написан текст вакансии, — не требование к языку (требуемый английский — поле «Английский»). '
  + 'Если язык не определён (слишком короткий текст), вакансия по языку не скрывается и не удаляется. '
  + 'Скрываются и удаляются только новые вакансии; уже собранные — фильтром ленты «Язык вакансии» и «Скрыть отфильтрованные».'
const SHARE_HELP = 'Язык считается языком вакансии, если на нём написано не меньше этой доли текста: при 20 % двуязычный '
  + 'пост — на обоих языках, при 50 % решает основной язык. Язык уже собранных вакансий пересчитается в фоне.'

/** The language of a vacancy's text (spec 030 §5): the mode, the allowed languages, the share. */
function LanguageSettingsCard({ language, set }: { language: VacancyLanguageSettings; set: (path: string, value: unknown) => void }) {
  const mode = language.mode ?? LANGUAGE_DEFAULTS.mode
  const allowed = language.allowed ?? LANGUAGE_DEFAULTS.allowed
  const facets = useFacets()
  // Languages met in the database first, then the rest the detector names (spec 030 §5).
  const met = (facets.data?.values.language ?? []).map(([code]) => code)
  const codes = [...new Set([...allowed, ...met, ...Object.keys(LANGUAGE_NAMES)])]
  const data = codes.map((code) => ({ value: code, label: `${languageName(code)} — ${code}` }))
  return (
    <Card withBorder>
      <Title order={5} mb="sm"><HelpLabel label="Язык вакансии" help={LANGUAGE_HELP} /></Title>
      <SimpleGrid cols={{ base: 1, md: 3 }}>
        <Input.Wrapper label="Определение языка" description={LANGUAGE_MODES.find((m) => m.value === mode)?.help}>
          <SegmentedControl fullWidth mt={4} styles={{ label: { fontSize: 12 } }} value={mode} data={LANGUAGE_MODES.map(({ value, label }) => ({ value, label }))}
            onChange={(v) => set('vacancy_language.mode', v === LANGUAGE_DEFAULTS.mode ? undefined : v)} />
        </Input.Wrapper>
        <MultiSelect label="Разрешённые языки" description="остальные скрываются или удаляются по режиму" searchable
          disabled={mode === 'off'} data={data} value={allowed}
          error={(mode === 'hide' || mode === 'delete') && !allowed.length ? 'Пустой список скрыл бы все вакансии' : undefined}
          onChange={(v) => set('vacancy_language.allowed', v)} />
        <NumberInput label={<HelpLabel label="Порог доли языка, %" help={SHARE_HELP} />} description="5–50; 50 — решает основной язык"
          disabled={mode === 'off'} min={5} max={50} placeholder={String(LANGUAGE_DEFAULTS.min_share * 100)}
          value={language.min_share === undefined ? '' : Math.round(language.min_share * 100)}
          onChange={(v) => set('vacancy_language.min_share', v === '' ? undefined : Number(v) / 100)} />
      </SimpleGrid>
    </Card>
  )
}

/** Returning hidden positions (spec 029 §5): the default and per-reason overrides. */
function HidingSettingsCard({ hiding, set }: { hiding: HidingSettings; set: (path: string, value: unknown) => void }) {
  const watched = HIDE_REASONS.filter((r) => r.watches)
  return (
    <Card withBorder>
      <Title order={5} mb="sm">Скрытие</Title>
      <SimpleGrid cols={{ base: 1, md: 4 }}>
        <Select label={<HelpLabel label="Возвращать скрытые" help={RETURN_HELP} />} value={hiding.return ?? 'better'} allowDeselect={false}
          data={RETURN_MODES} onChange={(v) => set('hiding.return', v === 'better' ? undefined : v)} />
        {watched.map((r) => (
          <Select key={r.key} label={r.label} placeholder="как по умолчанию" clearable value={hiding.reasons?.[r.key] ?? null}
            data={RETURN_MODES} onChange={(v) => set(`hiding.reasons.${r.key}`, v ?? undefined)} />
        ))}
      </SimpleGrid>
    </Card>
  )
}

// «Few skills» (spec 011 §6.2): have / total required skills → score without and with the flag.
const FEW_SKILLS_EXAMPLES: [string, number, number][] = [
  ['0 из 1', 0, 75], ['1 из 2', 50, 75], ['0 из 2', 0, 50], ['1 из 3', 33, 50], ['2 из 3', 67, 75], ['3 из 6', 50, 50],
]

/** How the skill match is scored (spec 001 §8.5, 011 §6.2). */
function RankingTab({ doc, setDoc }: { doc: Doc; setDoc: (d: Doc) => void }) {
  const on: boolean = doc.ranking?.soften_few_skills ?? true
  const toggle = (checked: boolean) => {
    const next = setPath(doc, ['ranking', 'soften_few_skills'], checked ? undefined : false)
    if (next.ranking && Object.keys(next.ranking).length === 0) delete next.ranking  // back to the default
    setDoc(next)
  }
  return (
    <Card withBorder>
      <Title order={5} mb="xs">Оценка совпадения навыков</Title>
      <Switch label="Мягче к коротким вакансиям" checked={on}
        onChange={(e) => toggle(e.currentTarget.checked)} />
      <Text size="sm" c="dimmed" mt="xs" maw={720}>
        У вакансий с парой навыков — обычно укороченные описания из LinkedIn или агрегаторов — один недостающий
        навык обваливает оценку. С флагом недостающее делится не на число навыков вакансии, а минимум на 4:
        один недостающий обязательный навык стоит не больше 25 пунктов. «Будет плюсом» весит половину. От 4 навыков
        оценка не меняется. Действует везде: бейдж и сортировка ленты, фильтр по совпадению, отклики, аналитик.
      </Text>
      <Table mt="sm" maw={420} withRowBorders={false} verticalSpacing={2}>
        <Table.Thead>
          <Table.Tr><Table.Th>Есть навыков</Table.Th><Table.Th>Без флага</Table.Th><Table.Th>С флагом</Table.Th></Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {FEW_SKILLS_EXAMPLES.map(([label, plain, soft]) => (
            <Table.Tr key={label}><Table.Td>{label}</Table.Td><Table.Td>{plain}%</Table.Td><Table.Td>{soft}%</Table.Td></Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  )
}

/** The YAML tab's files (spec 001 §8.5): settings.yaml and the registries; secrets — never. */
const YAML_FILES: { value: 'settings' | YamlFile['name']; label: string }[] = [
  { value: 'settings', label: 'settings.yaml' },
  { value: 'llm', label: 'llm.yaml' },
  { value: 'chat', label: 'chat.yaml' },
  { value: 'prompts', label: 'prompts.yaml' },
  { value: 'skills', label: 'skills.yaml' },
  { value: 'specializations', label: 'specializations.yaml' },
  { value: 'places', label: 'places.yaml' },
]

function YamlTab({ text, setText, path, errors }: { text: string; setText: (t: string) => void; path: string; errors?: string[] }) {
  const scheme = useComputedColorScheme('light')
  return (
    <Stack>
      <Text size="sm" c="dimmed">{path} — комментарии сохраняются. Перед сохранением файл проверяется.</Text>
      {errors && errors.length > 0 && (
        <Alert color="red" title="В файле ошибки — используется последняя валидная версия">
          {errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      <Card withBorder p={0} style={{ overflow: 'hidden' }}>
        <CodeMirror value={text} onChange={setText} extensions={[yaml()]} theme={scheme} minHeight="400px" basicSetup={{ foldGutter: false }} />
      </Card>
    </Stack>
  )
}

// Why a vacancy is excluded (spec 030 §8).
const EXCLUSION_REASONS: Record<string, string> = { manual: 'Удалена вручную', language: 'Язык' }

function ExclusionsTab() {
  const [q, setQ] = useState('')
  const [debouncedQ] = useDebouncedValue(q, 300)
  const [sourceId, setSourceId] = useState<string | null>(null)
  const [reason, setReason] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<number[]>([])
  const limit = 50
  const sources = useSources()
  const list = useExclusions({ q: debouncedQ || undefined, source_id: sourceId ?? undefined, reason: reason ?? undefined, offset: (page - 1) * limit, limit })
  const invalidate = useInvalidateVacancies()
  const remove = useMutation({
    mutationFn: (ids: number[]) => api<{ count: number }>('/exclusions/delete', { method: 'POST', json: { ids } }),
    onSuccess: (r) => {
      notifications.show({ message: `Убрано из списка: ${r.count}. Эти вакансии снова соберутся, если они ещё есть на площадке.` })
      setSelected([])
      invalidate()
    },
  })
  const confirm = (ids: number[]) =>
    modals.openConfirmModal({
      title: 'Убрать из списка исключённых?',
      children: <Text size="sm">Вакансий: {ids.length}. При следующем прогоне они могут быть собраны снова (ручные правки не восстановятся).</Text>,
      labels: { confirm: 'Убрать', cancel: 'Отмена' },
      onConfirm: () => remove.mutate(ids),
    })
  const items = list.data?.items ?? []
  const allSelected = items.length > 0 && items.every((i) => selected.includes(i.id))

  return (
    <Stack>
      <Text size="sm" c="dimmed">
        Удалённые вакансии и новые не на разрешённом языке (режим «Удалять», спека 030). Сборщик их
        пропускает, пока они в этом списке.
      </Text>
      <Group>
        <TextInput placeholder="Поиск по названию или компании" value={q} onChange={(e) => (setQ(e.currentTarget.value), setPage(1))} w={320} />
        <Select placeholder="Все источники" clearable value={sourceId} onChange={(v) => (setSourceId(v), setPage(1))}
          data={(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))} />
        <Select placeholder="Все причины" clearable value={reason} onChange={(v) => (setReason(v), setPage(1))}
          data={Object.entries(EXCLUSION_REASONS).map(([value, label]) => ({ value, label }))} w={180} />
        <Button variant="light" disabled={!selected.length} onClick={() => confirm(selected)} loading={remove.isPending}>
          Убрать выбранные ({selected.length})
        </Button>
      </Group>
      {list.data === undefined ? <QueryStatus query={list} /> : (
        <Card withBorder p={0}>
          <Table.ScrollContainer minWidth={720}>
            <Table verticalSpacing={6}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th w={40}>
                    <Checkbox checked={allSelected} indeterminate={!allSelected && selected.length > 0}
                      onChange={() => setSelected(allSelected ? [] : items.map((i) => i.id))} />
                  </Table.Th>
                  <Table.Th>Вакансия</Table.Th>
                  <Table.Th>Источник</Table.Th>
                  <Table.Th>Причина</Table.Th>
                  <Table.Th>Удалена</Table.Th>
                  <Table.Th />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {items.map((e) => (
                  <Table.Tr key={e.id}>
                    <Table.Td>
                      <Checkbox checked={selected.includes(e.id)}
                        onChange={() => setSelected(selected.includes(e.id) ? selected.filter((x) => x !== e.id) : [...selected, e.id])} />
                    </Table.Td>
                    <Table.Td>
                      {e.url ? <Anchor href={e.url} target="_blank" size="sm">{e.title}</Anchor> : <Text size="sm">{e.title}</Text>}
                      {e.company && <Text size="xs" c="dimmed">{e.company}</Text>}
                    </Table.Td>
                    <Table.Td><Text size="sm">{e.source_id}</Text></Table.Td>
                    <Table.Td><Text size="sm">{EXCLUSION_REASONS[e.reason] ?? e.reason}</Text></Table.Td>
                    <Table.Td><Text size="sm">{formatDate(e.deleted_at)}</Text></Table.Td>
                    <Table.Td><Button size="xs" variant="subtle" onClick={() => confirm([e.id])}>Убрать</Button></Table.Td>
                  </Table.Tr>
                ))}
                {!items.length && (
                  <Table.Tr><Table.Td colSpan={6}><Text size="sm" c="dimmed" ta="center" py="md">Список пуст</Text></Table.Td></Table.Tr>
                )}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
      )}
      {(list.data?.total ?? 0) > limit && (
        <Pagination total={Math.ceil((list.data?.total ?? 0) / limit)} value={page} onChange={setPage} />
      )}
    </Stack>
  )
}

const TABS = ['general', 'notifications', 'skills', 'specializations', 'places', 'companies', 'llm', 'prompts', 'chat', 'ranking', 'exclusions', 'yaml']

export function SettingsPage() {
  const { tab: tabParam } = useParams()
  const navigate = useNavigate()
  const tab = tabParam ?? 'general'
  const settings = useSettings()
  const save = useSaveSettings()
  const [doc, setDoc] = useState<Doc | null>(null)
  const [text, setText] = useState('')
  const [recalculate, setRecalculate] = useState(false)
  // The YAML tab's file: `?file=`; unsaved edits of each file stay while another one is open.
  const [searchParams, setSearchParams] = useSearchParams()
  const fileParam = searchParams.get('file')
  const yamlFile = YAML_FILES.find((f) => f.value === fileParam)?.value ?? 'settings'
  const files = useYamlFiles(tab === 'yaml' && yamlFile !== 'settings')
  const saveFile = useSaveYamlFile()
  const [fileEdits, setFileEdits] = useState<Partial<Record<YamlFile['name'], string>>>({})
  // The chat and LLM tabs keep their own drafts; leaving them must ask first (spec 001 §8.0).
  const [chatDirty, setChatDirty] = useState(false)
  const [llmDirty, setLlmDirty] = useState(false)
  const [promptsDirty, setPromptsDirty] = useState(false)

  useEffect(() => {
    if (settings.data) {
      setDoc(settings.data.document)
      setText(settings.data.raw)
    }
  }, [settings.data])

  const data = settings.data
  const otherFile = tab === 'yaml' && yamlFile !== 'settings' ? yamlFile : null
  const file = otherFile ? files.data?.find((f) => f.name === otherFile) : undefined
  const fileText = otherFile && file ? fileEdits[otherFile] ?? file.raw : ''
  const pageDirty = !!data && !!doc && (
    otherFile
      ? !!file && fileText !== file.raw
      : tab === 'yaml' ? text !== data.raw : JSON.stringify(doc) !== JSON.stringify(data.document)
  )
  const localDraftDirty = (tab === 'chat' && chatDirty) || (tab === 'llm' && llmDirty) || (tab === 'prompts' && promptsDirty)
  const unsaved = pageDirty || localDraftDirty || Object.keys(fileEdits).length > 0
  const tabPath = tab === 'general' ? '/settings' : `/settings/${tab}`
  useLeaveGuard(unsaved, {
    text: 'Несохранённые правки настроек пропадут.',
    shouldBlock: ({ currentLocation, nextLocation }) => {
      const inSettings = (path: string) => path === '/settings' || path.startsWith('/settings/')
      // The shared document and the YAML edits survive a tab switch; the chat/LLM drafts do not.
      if (inSettings(currentLocation.pathname) && inSettings(nextLocation.pathname)) {
        return localDraftDirty && nextLocation.pathname !== tabPath
      }
      return unsaved
    },
  })

  if (!TABS.includes(tab)) return <Navigate to="/settings" replace />
  if (data === undefined) return <QueryStatus query={settings} />
  if (!doc) return <Center py="xl"><Loader /></Center>
  const reload = async () => {
    save.reset()
    const fresh = await settings.refetch()
    if (fresh.data) {
      setDoc(fresh.data.document)
      setText(fresh.data.raw)
    }
  }
  const setFileText = (t: string) => otherFile && setFileEdits((e) => {
    // Back to the saved text — no unsaved edit left.
    if (file && t === file.raw) {
      const rest = { ...e }
      delete rest[otherFile]
      return rest
    }
    return { ...e, [otherFile]: t }
  })
  const dropFileEdit = (name: YamlFile['name']) => setFileEdits((e) => {
    const rest = { ...e }
    delete rest[name]
    return rest
  })
  const pickFile = (value: string) => {
    saveFile.reset()
    setSearchParams(value === 'settings' ? {} : { file: value }, { replace: true })
  }
  const editable = tab === 'general' || tab === 'notifications' || tab === 'ranking' || (tab === 'yaml' && (!otherFile || !!file))
  const deadlineChanged = (doc.applications?.deadline_days ?? null) !== ((data.document as Doc).applications?.deadline_days ?? null)
  const onSave = () =>
    otherFile && file
      ? saveFile.mutate({ name: otherFile, text: fileText, version: file.version }, {
        onSuccess: () => {
          dropFileEdit(otherFile)
          notifications.show({ message: `${YAML_FILES.find((f) => f.value === otherFile)?.label} сохранён` })
        },
      })
      : tab === 'yaml'
      ? save.mutate({ text, version: data.version }, { onSuccess: () => notifications.show({ message: 'settings.yaml сохранён' }) })
      : save.mutate({ document: doc as SettingsDocument, version: data.version, recalculate_deadline: deadlineChanged && recalculate }, {
        onSuccess: () => {
          setRecalculate(false)
          notifications.show({ message: 'Настройки сохранены в settings.yaml' })
        },
      })
  const reloadFile = async () => {
    if (!otherFile) return
    saveFile.reset()
    await files.refetch()
    dropFileEdit(otherFile)
  }
  const onCancel = () => {
    setRecalculate(false)
    if (otherFile) dropFileEdit(otherFile)
    else if (tab === 'yaml') setText(data.raw)
    else setDoc(data.document)
  }
  const savedFeedReview = data?.document.feed_review
  const feedReviewDirty =
    !!doc &&
    JSON.stringify(doc.feed_review ?? {}) !== JSON.stringify(savedFeedReview ?? {})
  const cancelFeedReview = () => {
    if (!doc) return
    const next = structuredClone(doc)
    if (savedFeedReview === undefined) delete next.feed_review
    else next.feed_review = structuredClone(savedFeedReview)
    setDoc(next)
  }

  return (
    <Stack maw={1200}>
      <PageHeader>Настройки</PageHeader>
      <Tabs value={tab} onChange={(v) => navigate(v === 'general' ? '/settings' : `/settings/${v}`)}>
        <Sticky mb="md">
          <Tabs.List>
            <Tabs.Tab value="general">Основное</Tabs.Tab>
            <Tabs.Tab value="notifications">Уведомления</Tabs.Tab>
            <Tabs.Tab value="skills">Навыки</Tabs.Tab>
            <Tabs.Tab value="specializations">Специализации</Tabs.Tab>
            <Tabs.Tab value="places">Локации</Tabs.Tab>
            <Tabs.Tab value="companies">Компании</Tabs.Tab>
            <Tabs.Tab value="llm">LLM</Tabs.Tab>
            <Tabs.Tab value="prompts">Промпты</Tabs.Tab>
            <Tabs.Tab value="chat">Чат</Tabs.Tab>
            <Tabs.Tab value="ranking">Ранжирование</Tabs.Tab>
            <Tabs.Tab value="exclusions">Исключённые вакансии</Tabs.Tab>
            <Tabs.Tab value="yaml">YAML</Tabs.Tab>
            {editable && (
              <Box ms="auto" pb={6}>
                <SaveButtons dirty={pageDirty} saving={save.isPending} onSave={onSave} onCancel={onCancel} />
              </Box>
            )}
          </Tabs.List>
        </Sticky>
        {((editable && (otherFile ? saveFile.error : save.error)) || data.warnings.length > 0) && (
          <Stack mb="md" gap="sm">
            {editable && (otherFile
              ? <SaveErrors error={saveFile.error} onReload={reloadFile} />
              : <SaveErrors error={save.error} onReload={reload} />)}
            {data.warnings.length > 0 && (
              <Alert color="yellow" title="Неизвестные ключи в settings.yaml — игнорируются">
                {data.warnings.map((w) => <Text key={w} size="sm">{w}</Text>)}
              </Alert>
            )}
          </Stack>
        )}
        <Tabs.Panel value="general">
          <Text size="sm" c="dimmed" mb="sm">
            Источники и их параметры — на странице <Anchor component={Link} to="/sources" size="sm">«Источники и прогоны»</Anchor>.
          </Text>
          <GeneralTab doc={doc} setDoc={setDoc} deadlineChanged={deadlineChanged} recalculate={recalculate} setRecalculate={setRecalculate} />
        </Tabs.Panel>
        <Tabs.Panel value="notifications"><NotificationsTab doc={doc} setDoc={setDoc} /></Tabs.Panel>
        <Tabs.Panel value="skills">{tab === 'skills' && <SkillsTab />}</Tabs.Panel>
        <Tabs.Panel value="specializations">{tab === 'specializations' && <SpecializationsTab />}</Tabs.Panel>
        <Tabs.Panel value="places">{tab === 'places' && <PlacesTab />}</Tabs.Panel>
        <Tabs.Panel value="companies">{tab === 'companies' && <CompaniesTab />}</Tabs.Panel>
        <Tabs.Panel value="llm">{tab === 'llm' && <LlmTab onDirtyChange={setLlmDirty} />}</Tabs.Panel>
        <Tabs.Panel value="prompts">{tab === 'prompts' && <PromptsTab onDirtyChange={setPromptsDirty} />}</Tabs.Panel>
        <Tabs.Panel value="chat">
          {tab === 'chat' && (
            <Stack>
              <FeedReviewSettings
                doc={doc}
                dirty={feedReviewDirty}
                saving={save.isPending}
                onSave={onSave}
                onCancel={cancelFeedReview}
                set={(path, value, keepNull) =>
                  setDoc(setPath(doc, path.split('.'), value, keepNull))
                }
              />
              <ChatTab onDirtyChange={setChatDirty} />
            </Stack>
          )}
        </Tabs.Panel>
        <Tabs.Panel value="ranking"><RankingTab doc={doc} setDoc={setDoc} /></Tabs.Panel>
        <Tabs.Panel value="exclusions"><ExclusionsTab /></Tabs.Panel>
        <Tabs.Panel value="yaml">
          <Stack>
            <SegmentedControl data={YAML_FILES} value={yamlFile} onChange={pickFile} style={{ alignSelf: 'flex-start' }} />
            {!otherFile ? (
              <YamlTab text={text} setText={setText} path={data.path} />
            ) : file ? (
              <YamlTab key={otherFile} text={fileText} setText={setFileText} path={file.path} errors={file.errors} />
            ) : (
              <QueryStatus query={files} />
            )}
          </Stack>
        </Tabs.Panel>
      </Tabs>
    </Stack>
  )
}
