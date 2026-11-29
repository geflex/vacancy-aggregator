import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Checkbox,
  Code,
  Group,
  Loader,
  Modal,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconExternalLink, IconRefresh, IconSparkles } from '@tabler/icons-react'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { ApiError } from '../api/client'
import {
  useApplyCvAdaptation,
  useCvAdaptation,
  useCvAdaptationCompare,
  useCvAdaptations,
  useCvVacancySkills,
  useCvVariant,
  useGenerateCvAdaptation,
  useVacancy,
} from '../api/hooks'
import { useLlmConfig } from '../api/llm'
import type {
  CvAdaptation,
  CvAdaptationDetail,
  CvAdaptationStatus,
  CvVacancySkill,
  VacancyDetail,
} from '../api/types'
import { ItemAccordion } from '../components/ItemAccordion'
import { FoldCard } from '../components/FoldCard'
import { MemoryHint } from '../components/memory/MemoryHint'
import { PageHeader } from '../components/PageHeader'
import { QueryErrorAlert, QueryStatus } from '../components/QueryStatus'
import { SplitView } from '../components/SplitView'
import { AlignedDiff } from '../components/AlignedDiff'
import { CvPreview } from '../components/cv/Preview'
import { TailorDiff } from '../components/cv/TailorDiff'
import { OrderedComparison } from '../components/cv/compare/OrderedComparison'
import { PdfPair } from '../components/cv/compare/PdfPair'
import { SideIssues, SideSummary } from '../components/cv/compare/Sides'
import { formatDate } from '../lib/format'

const STATUS: Record<CvAdaptationStatus, { label: string; color: string }> = {
  running: { label: 'идёт', color: 'blue' },
  pending: { label: 'ждёт решения', color: 'yellow' },
  applied: { label: 'применена', color: 'green' },
  rejected: { label: 'отклонена', color: 'gray' },
  error: { label: 'ошибка', color: 'red' },
  superseded: { label: 'устарела', color: 'orange' },
}

const SKILL_STATUS: Record<CvVacancySkill['status'], { label: string; color: string }> = {
  in_cv: { label: 'в резюме', color: 'green' },
  hidden: { label: 'скрыт', color: 'orange' },
  core: { label: 'без упоминания', color: 'teal' },
  in_profile: { label: 'есть в профиле', color: 'blue' },
  none: { label: 'нет опыта', color: 'gray' },
}

const SECTION_ORDER = ['Заголовок и «О себе»', 'Опыт', 'Навыки']

const REASONS: Record<string, string> = {
  hidden: 'скрыт в навыках',
  stack_hidden: 'скрыт в стеках',
  removed: 'убран из стека',
  no_category: 'нет группы в профиле',
  excluded: 'исключён полностью',
}

const NO_ACCEPTED: Set<string> = new Set()

type Tab = 'edits' | 'text' | 'side'

const TABS: { value: Tab; label: string }[] = [
  { value: 'edits', label: 'Правки' },
  { value: 'text', label: 'Текст' },
  { value: 'side', label: 'Рядом' },
]

function count(adaptation: CvAdaptation) {
  const applied = adaptation.suggestions.filter((s) => s.status === 'applied').length
  return { proposed: adaptation.suggestions.length, applied }
}

function adaptationLabel(adaptation: CvAdaptation) {
  const { proposed } = count(adaptation)
  const decided = adaptation.status === 'applied' || adaptation.status === 'rejected'
  return [
    formatDate(adaptation.created_at),
    adaptation.model,
    STATUS[adaptation.status].label,
    `предложений ${proposed}${decided ? `, применено ${count(adaptation).applied}` : ''}`,
  ].join(' · ')
}

/** The suggestions a waiting adaptation starts with: everything the model did not drop (spec 037 §5.1). */
function defaultAccepted(adaptation: CvAdaptationDetail): Set<string> {
  return new Set(adaptation.suggestions.filter((s) => s.status !== 'rejected').map((s) => s.id))
}

/** The suggestion rows with their checkboxes: one decision per edit (spec 037 §5.1). */
function Suggestions({ adaptation, accepted, onToggle, groupNames }: {
  adaptation: CvAdaptationDetail
  accepted: Set<string>
  onToggle: (id: string, on: boolean) => void
  groupNames: Record<string, string>
}) {
  const wait = adaptation.status === 'pending'
  const [open, setOpen] = useState<string | null>(null)
  const sections = [...new Set(adaptation.suggestions.map((s) => s.section))].sort(
    (a, b) => SECTION_ORDER.indexOf(a) - SECTION_ORDER.indexOf(b),
  )
  return (
    <Stack gap="sm">
      {adaptation.suggestions.length === 0 ? (
        <Text size="sm" c="dimmed">Модель не нашла, что изменить.</Text>
      ) : (
        sections.map((section) => (
          <Stack key={section} gap={4}>
            <Text size="sm" fw={500}>{section}</Text>
            <ItemAccordion
              items={adaptation.suggestions.filter((s) => s.section === section)}
              keyOf={(s) => s.id}
              leading={(s) => (
                <Checkbox
                  size="xs"
                  aria-label={wait ? 'Принять правку' : s.status === 'applied' ? 'Применена' : 'Отклонена'}
                  checked={wait ? accepted.has(s.id) : s.status === 'applied'}
                  disabled={!wait}
                  onChange={(e) => onToggle(s.id, e.currentTarget.checked)}
                />
              )}
              title={(s) => `${s.ref} — ${s.target}`}
              summary={(s) => s.reason}
              actions={() => null}
              value={open}
              onChange={setOpen}
            >
              {(s) => (
                <Stack gap="xs">
                  <Text size="sm" fw={500}>{s.ref} — {s.target}</Text>
                  <Text size="xs" c="dimmed">{s.reason}</Text>
                  {s.note && <Text size="xs" c="orange.8">{s.note}</Text>}
                  <TailorDiff suggestion={s} groupNames={groupNames} />
                </Stack>
              )}
            </ItemAccordion>
          </Stack>
        ))
      )}
      {adaptation.warnings.length > 0 && (
        <Tooltip
          label={adaptation.warnings.map((w) => `${w.kind || '—'}: ${w.reason}`).join('\n')}
          multiline
          w={360}
        >
          <Text size="xs" c="dimmed" w="fit-content">отброшено: {adaptation.warnings.length}</Text>
        </Tooltip>
      )}
    </Stack>
  )
}

function VacancySkills({ variantId }: { variantId: number }) {
  const skills = useCvVacancySkills(variantId, true)
  if (skills.data === undefined) return <QueryStatus query={skills} size="xs" py="xs" />
  if (!skills.data.length) return <Text size="sm" c="dimmed">У вакансии нет навыков.</Text>
  return (
    <Stack gap={4}>
      {skills.data.map((s) => (
        <Group key={s.name} gap="xs">
          <Badge color={SKILL_STATUS[s.status].color} variant="light" w={150}>{SKILL_STATUS[s.status].label}</Badge>
          <Text size="sm">{s.name}</Text>
          {s.reasons.length > 0 && (
            <Text size="xs" c="dimmed">{s.reasons.map((r) => REASONS[r]).join(', ')}</Text>
          )}
        </Group>
      ))}
    </Stack>
  )
}

function VacancySide({ vacancyId, variantId }: { vacancyId: number; variantId: number }) {
  const vacancy = useVacancy(vacancyId)
  if (vacancy.data === undefined) return <Card withBorder><QueryStatus query={vacancy} /></Card>
  return <VacancyPanel vacancy={vacancy.data} variantId={variantId} />
}

function VacancyPanel({ vacancy, variantId }: { vacancy: VacancyDetail; variantId: number }) {
  return (
    <Card withBorder>
      <Stack gap="sm">
        <Stack gap={2}>
          <Anchor component={Link} to={`/vacancies/${vacancy.id}`} size="sm" fw={500}>
            {vacancy.title} <IconExternalLink size={12} />
          </Anchor>
          {vacancy.company && <Text size="xs" c="dimmed">{vacancy.company}</Text>}
        </Stack>
        <Text size="sm" mah="45dvh" style={{ whiteSpace: 'pre-wrap', overflowY: 'auto' }}>
          {vacancy.description_text || 'Без описания'}
        </Text>
        <VacancySkills variantId={variantId} />
      </Stack>
    </Card>
  )
}

/** The right column: the vacancy or the PDF of the accepted suggestions, and both PDFs in a
 * full-screen window (spec 037 §5.1). */
function RightPanel({ variantId, variantName, vacancyId, previewUrl, previewVersion }: {
  variantId: number
  variantName: string
  vacancyId: number | null
  previewUrl: string | null
  previewVersion: string
}) {
  const [mode, setMode] = useState<'vacancy' | 'pdf'>('vacancy')
  const [pdfOpen, setPdfOpen] = useState(false)
  const variantPdf = `/api/cv/variants/${variantId}/pdf?download=false`
  return (
    <div className="vacancy-split-side" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <Group gap="xs" justify="space-between">
        <Group gap="xs">
          <SegmentedControl
            size="xs"
            value={mode}
            onChange={(value) => setMode(value as 'vacancy' | 'pdf')}
            data={[{ value: 'vacancy', label: 'Вакансия' }, { value: 'pdf', label: 'PDF' }]}
          />
          {mode === 'pdf' && previewUrl === null && <Text size="xs" c="dimmed">Правок нет — PDF варианта.</Text>}
        </Group>
        <Tooltip label="Появятся после генерации правок" disabled={previewUrl !== null}>
          <span>
            <Button size="compact-xs" variant="subtle" disabled={previewUrl === null} onClick={() => setPdfOpen(true)}>
              Сравнить PDF
            </Button>
          </span>
        </Tooltip>
      </Group>
      {mode === 'vacancy' ? (
        vacancyId === null ? (
          <Card withBorder><Text size="sm" c="dimmed">Вакансия не привязана.</Text></Card>
        ) : (
          <VacancySide vacancyId={vacancyId} variantId={variantId} />
        )
      ) : (
        <CvPreview url={previewUrl ?? variantPdf} version={previewVersion} />
      )}
      <Modal opened={pdfOpen} onClose={() => setPdfOpen(false)} fullScreen title="PDF: было и стало" padding="md">
        {previewUrl && (
          <PdfPair
            left={{ name: variantName, url: variantPdf, version: 'before' }}
            right={{ name: 'После отмеченных правок', url: previewUrl, version: previewVersion }}
          />
        )}
      </Modal>
    </div>
  )
}

/** Tailoring a variant to its vacancy: the same comparison screen as 032 for the current resume
 * and the accepted suggestions' result, with decisions in their own tab (spec 037 §5.1). */
export function CvTailorPage() {
  const variantId = Number(useParams().id)
  const [searchParams] = useSearchParams()
  const variant = useCvVariant(variantId)
  const llm = useLlmConfig()
  const history = useCvAdaptations(variantId)
  // A link from the chat opens that adaptation (spec 045 §7.1).
  const [picked, setPicked] = useState<number | null>(Number(searchParams.get('adaptation')) || null)
  const [commandChoice, setCommand] = useState<string | null>(null)
  const tailorCommands = (llm.data?.commands ?? []).filter((c) => c.kind === 'tailor' && c.enabled)
  const fallbackCommand = llm.data?.defaults.tailor && tailorCommands.some((c) => c.id === llm.data?.defaults.tailor)
    ? llm.data.defaults.tailor
    : (tailorCommands[0]?.id ?? null)
  const command = commandChoice ?? fallbackCommand
  const currentId = picked ?? history.data?.[0]?.id ?? null
  const detail = useCvAdaptation(currentId)
  // The decisions live above the rows: the comparison and the PDF are built from them (spec §5.1).
  const [decisions, setDecisions] = useState<{ id: number; accepted: Set<string> } | null>(null)
  const loaded = detail.data
  const wait = loaded?.status === 'pending'
  const accepted = wait && loaded
    ? (decisions?.id === loaded.id ? decisions.accepted : defaultAccepted(loaded))
    : NO_ACCEPTED
  const acceptedIds = loaded ? loaded.suggestions.filter((s) => accepted.has(s.id)).map((s) => s.id) : []
  const compare = useCvAdaptationCompare(wait && loaded ? loaded.id : null, acceptedIds)
  const [tab, setTab] = useState<Tab>('edits')
  // The tailor screen starts with only the differences, as its comparison is the main content.
  const [onlyDiff, setOnlyDiff] = useState(true)
  const [aligned, setAligned] = useState(false)
  const generate = useGenerateCvAdaptation(variantId)
  const apply = useApplyCvAdaptation(variantId)
  const navigate = useNavigate()
  const toggle = (id: string, on: boolean) => {
    if (!loaded) return
    const next = new Set(decisions?.id === loaded.id ? decisions.accepted : defaultAccepted(loaded))
    if (on) next.add(id)
    else next.delete(id)
    setDecisions({ id: loaded.id, accepted: next })
  }
  const applyChoices = (chosen: string[]) => {
    if (!loaded) return
    apply.mutate(
      { id: loaded.id, accepted: chosen, baseHash: loaded.base_hash },
      {
        onSuccess: (data) => {
          notifications.show({
            message: chosen.length ? `Применено правок: ${chosen.length}` : 'Адаптация отклонена',
          })
          navigate(`/cv/${data.variant.id}`)
        },
      },
    )
  }
  const applyChosen = () =>
    modals.openConfirmModal({
      title: 'Применить правки?',
      children: <Text size="sm">Применить {acceptedIds.length} правок к варианту?</Text>,
      labels: { confirm: 'Применить', cancel: 'Отмена' },
      onConfirm: () => applyChoices(acceptedIds),
    })
  const rejectAll = () =>
    modals.openConfirmModal({
      title: 'Отклонить все правки?',
      children: <Text size="sm">Адаптация закроется без изменений варианта.</Text>,
      labels: { confirm: 'Отклонить все', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => applyChoices([]),
    })
  if (variant.data === undefined) return <QueryStatus query={variant} />
  if (!variant.data) return <Alert color="red">Вариант не найден</Alert>
  if (llm.data === undefined) return <QueryStatus query={llm} />
  if (history.data === undefined) return <QueryStatus query={history} />
  const v = variant.data
  const chosenCommand = tailorCommands.find((c) => c.id === command) ?? null
  const reason = !v.vacancy
    ? 'Сначала привяжите вакансию'
    : v.errors > 0
      ? 'В варианте есть ошибки: исправьте их в редакторе'
      : tailorCommands.length === 0
        ? 'Добавьте команду адаптации в настройках LLM'
        : !chosenCommand
          ? 'Выберите команду'
          : !chosenCommand.provider
            ? 'У команды не задан провайдер'
            : !llm.data.keys[chosenCommand.provider]?.set
              ? `Не задан ключ API провайдера ${chosenCommand.provider}`
              : null
  const current = loaded ?? history.data.find((a) => a.id === currentId) ?? null
  const groupNames = Object.fromEntries(v.resolution.cv.skills.map((g) => [g.category, g.name]))
  const applyError = apply.error
  const conflict = applyError instanceof ApiError && applyError.status === 409
  const previewVersion = `${loaded?.id ?? 'variant'}-${acceptedIds.join(',')}`
  const previewUrl = wait && loaded
    ? `/api/cv/adaptations/${loaded.id}/preview?accepted=${acceptedIds.join(',')}`
    : null
  const data = compare.data
  const run = () =>
    generate.mutate(command, {
      onSuccess: (row) => {
        setPicked(row.id)
        if (row.status === 'error') {
          notifications.show({ color: 'red', title: 'Модель не ответила', message: row.error ?? 'неизвестная ошибка', autoClose: 8000 })
        }
      },
    })
  return (
    <>
      <PageHeader>{`Адаптация: ${v.name}`}</PageHeader>
      <SplitView className="vacancy-split">
        <div className="vacancy-split-main">
          <Stack gap="sm">
            <Card withBorder>
              <Stack gap="sm">
                <Group gap="xs" align="flex-end">
                  <Select
                    size="xs"
                    label="Команда"
                    w={260}
                    data={tailorCommands.map((c) => ({ value: c.id, label: c.name || c.id }))}
                    value={command}
                    onChange={setCommand}
                    allowDeselect={false}
                    disabled={generate.isPending}
                  />
                  <Tooltip label={reason ?? ''} disabled={!reason}>
                    <span>
                      <Button
                        size="xs"
                        leftSection={<IconSparkles size={14} />}
                        disabled={!!reason || generate.isPending}
                        loading={generate.isPending}
                        onClick={run}
                      >
                        {history.data.length ? 'Сгенерировать заново' : 'Сгенерировать'}
                      </Button>
                    </span>
                  </Tooltip>
                  {history.data.length > 0 && (
                    <Select
                      size="xs"
                      label="История"
                      w={360}
                      data={history.data.map((a) => ({
                        value: String(a.id),
                        label: `${formatDate(a.created_at)} · ${a.model} · ${STATUS[a.status].label} · предложений ${a.suggestions.length}`,
                      }))}
                      value={currentId === null ? null : String(currentId)}
                      onChange={(value) => setPicked(value ? Number(value) : null)}
                      allowDeselect={false}
                    />
                  )}
                  <Anchor component={Link} to="/settings/llm" size="xs">Настройки LLM</Anchor>
                  <Anchor component={Link} to={`/cv/${v.id}`} size="xs">В редактор</Anchor>
                  {v.vacancy && (
                    <Anchor component={Link} to={`/vacancies/${v.vacancy.id}`} size="xs">Вакансия</Anchor>
                  )}
                </Group>
                <MemoryHint usage="tailor" />
                {current && (
                  <Group gap="xs">
                    <Badge color={STATUS[current.status].color} variant="light">{STATUS[current.status].label}</Badge>
                    <Text size="xs" c="dimmed">{adaptationLabel(current)}</Text>
                    {current.input_tokens !== null && (
                      <Text size="xs" c="dimmed">токены: {current.input_tokens}/{current.output_tokens ?? 0}</Text>
                    )}
                  </Group>
                )}
                {wait && data && (
                  <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
                    <SideSummary side={data.left} />
                    <SideSummary side={data.right} />
                  </SimpleGrid>
                )}
                {wait && loaded && (
                  <Group>
                    <Button
                      size="xs"
                      disabled={acceptedIds.length === 0 || apply.isPending}
                      loading={apply.isPending}
                      onClick={applyChosen}
                    >
                      Применить выбранные ({acceptedIds.length})
                    </Button>
                    <Button size="xs" variant="subtle" color="red" disabled={apply.isPending} onClick={rejectAll}>
                      Отклонить все
                    </Button>
                  </Group>
                )}
              </Stack>
            </Card>
            {loaded && (
              <FoldCard title="Что ушло провайдеру">
                <Stack gap="xs">
                  <Text size="xs" fw={600}>Системная инструкция</Text>
                  <Code block mah={220} style={{ overflow: 'auto', whiteSpace: 'pre-wrap' }}>
                    {loaded.system_prompt}
                  </Code>
                  <Text size="xs" fw={600}>Сообщение пользователя</Text>
                  <Code block mah={220} style={{ overflow: 'auto', whiteSpace: 'pre-wrap' }}>
                    {loaded.user_prompt}
                  </Code>
                </Stack>
              </FoldCard>
            )}
            {generate.error && (
              <Alert color="red" title="Не удалось сгенерировать">
                <Text size="sm">{generate.error.message}</Text>
                <Button size="xs" mt="xs" variant="white" color="red" onClick={run}>Повторить</Button>
              </Alert>
            )}
            {conflict && (
              <Alert color="orange" title="Резюме изменилось после генерации">
                <Text size="sm">Правки не записаны: сгенерируйте заново.</Text>
                <Button size="xs" mt="xs" variant="white" color="orange" leftSection={<IconRefresh size={14} />} onClick={run}>
                  Сгенерировать заново
                </Button>
              </Alert>
            )}
            {current && current.status === 'error' && (
              <Alert color="red" title="Генерация не удалась">
                <Text size="sm">{current.error}</Text>
                <Button size="xs" mt="xs" variant="white" color="red" onClick={run}>Повторить</Button>
              </Alert>
            )}
            {detail.isError && <QueryErrorAlert error={detail.error} onRetry={() => detail.refetch()} retrying={detail.isFetching} />}
            {!current ? (
              <Card withBorder>
                <Text size="sm" c="dimmed">Сгенерируйте правки под вакансию — модель предложит, что изменить, а вы решите, что применить.</Text>
              </Card>
            ) : loaded === undefined ? (
              <Card withBorder><QueryStatus query={detail} size="sm" py="md" /></Card>
            ) : !wait ? (
              <Card withBorder>
                <Suggestions adaptation={loaded} accepted={NO_ACCEPTED} onToggle={() => undefined} groupNames={groupNames} />
              </Card>
            ) : (
              <Card withBorder>
                <Stack gap="sm">
                  <Group justify="space-between">
                    <Group gap="xs">
                      <SegmentedControl
                        size="xs"
                        value={tab}
                        onChange={(value) => setTab(value as Tab)}
                        data={TABS}
                      />
                      {compare.isFetching && <Loader size="xs" />}
                    </Group>
                    <Group gap="md">
                      {tab === 'side' && (
                        <Switch
                          size="xs"
                          label="Выровнять порядок"
                          checked={aligned}
                          onChange={(e) => setAligned(e.currentTarget.checked)}
                        />
                      )}
                      {tab !== 'edits' && (
                        <Switch
                          size="xs"
                          label="Только различия"
                          checked={onlyDiff}
                          onChange={(e) => setOnlyDiff(e.currentTarget.checked)}
                        />
                      )}
                    </Group>
                  </Group>
                  {tab === 'edits' ? (
                    <Suggestions
                      adaptation={loaded}
                      accepted={accepted}
                      onToggle={toggle}
                      groupNames={groupNames}
                    />
                  ) : data === undefined ? (
                    <QueryStatus query={compare} size="sm" py="md" />
                  ) : tab === 'text' ? (
                    <Stack gap="sm">
                      {/* Only the text diff, but errors are never hidden (001 §8.0). */}
                      <SideIssues side={data.left} />
                      <SideIssues side={data.right} />
                      <AlignedDiff
                        left={data.text_neutral.left}
                        right={data.text_neutral.right}
                        onlyDiff={onlyDiff}
                        headers={['Было', 'Стало']}
                      />
                    </Stack>
                  ) : (
                    <Stack gap="sm">
                      <Text size="sm" c="dimmed">
                        Одинаковые элементы соединены линией; выровнять их в одну строку — переключателем.
                      </Text>
                      {data.lists.map((list) => (
                        <OrderedComparison key={list.key} list={list} aligned={aligned} onlyDiff={onlyDiff} />
                      ))}
                    </Stack>
                  )}
                </Stack>
              </Card>
            )}
          </Stack>
        </div>
        <RightPanel
          variantId={v.id}
          variantName={v.name}
          vacancyId={v.vacancy?.id ?? null}
          previewUrl={previewUrl}
          previewVersion={previewVersion}
        />
      </SplitView>
    </>
  )
}
