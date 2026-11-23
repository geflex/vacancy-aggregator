import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Select,
  Stack,
  Text,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconExternalLink, IconRefresh, IconSparkles } from '@tabler/icons-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { ApiError } from '../api/client'
import {
  useApplyCvAdaptation,
  useCvAdaptation,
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
import { PageHeader } from '../components/PageHeader'
import { QueryErrorAlert, QueryStatus } from '../components/QueryStatus'
import { SplitView } from '../components/SplitView'
import { TailorDiff } from '../components/cv/TailorDiff'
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

/** Suggestion rows with their checkboxes: one decision per edit (spec 037 §5.1). */
function Suggestions({ adaptation, onApply, applying, groupNames }: {
  adaptation: CvAdaptationDetail
  onApply: (accepted: string[]) => void
  applying: boolean
  groupNames: Record<string, string>
}) {
  const wait = adaptation.status === 'pending'
  const [accepted, setAccepted] = useState<Set<string>>(
    () => new Set(adaptation.suggestions.filter((s) => s.status !== 'rejected').map((s) => s.id)),
  )
  const [open, setOpen] = useState<string | null>(null)
  const chosen = adaptation.suggestions.filter((s) => accepted.has(s.id)).map((s) => s.id)
  const sections = [...new Set(adaptation.suggestions.map((s) => s.section))].sort(
    (a, b) => SECTION_ORDER.indexOf(a) - SECTION_ORDER.indexOf(b),
  )
  const toggle = (id: string, on: boolean) =>
    setAccepted((current) => {
      const next = new Set(current)
      if (on) next.add(id)
      else next.delete(id)
      return next
    })
  const apply = () =>
    modals.openConfirmModal({
      title: 'Применить правки?',
      children: <Text size="sm">Применить {chosen.length} правок к варианту?</Text>,
      labels: { confirm: 'Применить', cancel: 'Отмена' },
      onConfirm: () => onApply(chosen),
    })
  const rejectAll = () =>
    modals.openConfirmModal({
      title: 'Отклонить все правки?',
      children: <Text size="sm">Адаптация закроется без изменений варианта.</Text>,
      labels: { confirm: 'Отклонить все', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => onApply([]),
    })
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
                  onChange={(e) => toggle(s.id, e.currentTarget.checked)}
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
      {wait && (
        <Group>
          <Button size="xs" disabled={chosen.length === 0 || applying} loading={applying} onClick={apply}>
            Применить выбранные ({chosen.length})
          </Button>
          <Button size="xs" variant="subtle" color="red" disabled={applying} onClick={rejectAll}>
            Отклонить все
          </Button>
        </Group>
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

/** Tailoring a variant to its vacancy: suggestions, the vacancy and the history (spec 037 §5.1). */
export function CvTailorPage() {
  const variantId = Number(useParams().id)
  const variant = useCvVariant(variantId)
  const llm = useLlmConfig()
  const history = useCvAdaptations(variantId)
  const [picked, setPicked] = useState<number | null>(null)
  const [presetChoice, setPreset] = useState<string | null>(null)
  const preset = presetChoice ?? llm.data?.default_tailor_preset ?? llm.data?.tailor_presets[0]?.id ?? null
  const currentId = picked ?? history.data?.[0]?.id ?? null
  const detail = useCvAdaptation(currentId)
  const generate = useGenerateCvAdaptation(variantId)
  const apply = useApplyCvAdaptation(variantId)
  const navigate = useNavigate()
  if (variant.data === undefined) return <QueryStatus query={variant} />
  if (!variant.data) return <Alert color="red">Вариант не найден</Alert>
  if (llm.data === undefined) return <QueryStatus query={llm} />
  if (history.data === undefined) return <QueryStatus query={history} />
  const v = variant.data
  const presets = llm.data.tailor_presets
  const chosenPreset = presets.find((p) => p.id === preset) ?? null
  const reason = !v.vacancy
    ? 'Сначала привяжите вакансию'
    : v.errors > 0
      ? 'В варианте есть ошибки: исправьте их в редакторе'
      : presets.length === 0
        ? 'Добавьте пресет адаптации в настройках LLM'
        : !chosenPreset
          ? 'Выберите пресет'
          : !llm.data.keys[chosenPreset.provider]?.set
            ? `Не задан ключ API провайдера ${chosenPreset.provider}`
            : null
  const loaded = detail.data
  const current = loaded ?? history.data.find((a) => a.id === currentId) ?? null
  const groupNames = Object.fromEntries(v.resolution.cv.skills.map((g) => [g.category, g.name]))
  const applyError = apply.error
  const conflict = applyError instanceof ApiError && applyError.status === 409
  const run = () =>
    generate.mutate(preset, {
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
              <Stack gap="xs">
                <Group gap="xs" align="flex-end">
                  <Select
                    size="xs"
                    label="Пресет"
                    w={260}
                    data={presets.map((p) => ({ value: p.id, label: p.name || p.id }))}
                    value={preset}
                    onChange={setPreset}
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
                {current && (
                  <Group gap="xs">
                    <Badge color={STATUS[current.status].color} variant="light">{STATUS[current.status].label}</Badge>
                    <Text size="xs" c="dimmed">{adaptationLabel(current)}</Text>
                    {current.input_tokens !== null && (
                      <Text size="xs" c="dimmed">токены: {current.input_tokens}/{current.output_tokens ?? 0}</Text>
                    )}
                  </Group>
                )}
              </Stack>
            </Card>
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
            <Card withBorder>
              {!current ? (
                <Text size="sm" c="dimmed">Сгенерируйте правки под вакансию — модель предложит, что изменить, а вы решите, что применить.</Text>
              ) : loaded === undefined ? (
                <QueryStatus query={detail} size="sm" py="md" />
              ) : (
                <Suggestions
                  key={loaded.id}
                  adaptation={loaded}
                  applying={apply.isPending}
                  groupNames={groupNames}
                  onApply={(accepted) =>
                    apply.mutate(
                      { id: loaded.id, accepted, baseHash: loaded.base_hash },
                      {
                        onSuccess: (data) => {
                          notifications.show({
                            message: accepted.length ? `Применено правок: ${accepted.length}` : 'Адаптация отклонена',
                          })
                          navigate(`/cv/${data.variant.id}`)
                        },
                      },
                    )
                  }
                />
              )}
            </Card>
          </Stack>
        </div>
        <div className="vacancy-split-side">
          {v.vacancy ? <VacancySide vacancyId={v.vacancy.id} variantId={v.id} /> : (
            <Card withBorder><Text size="sm" c="dimmed">Вакансия не привязана.</Text></Card>
          )}
        </div>
      </SplitView>
    </>
  )
}
