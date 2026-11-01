import {
  ActionIcon,
  Anchor,
  Badge,
  Button,
  Card,
  FileInput,
  Group,
  Modal,
  Popover,
  SegmentedControl,
  Select,
  Stack,
  Text,
  Textarea,
  Timeline,
  Title,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { IconFileCv, IconFileText, IconNote, IconPlus, IconSend } from '@tabler/icons-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'

import { useApplicationMutation, useCvMatches, useCvVariants } from '../api/hooks'
import type { ApplicationEvent, VacancyDetail, VacancyItem } from '../api/types'
import { OUTCOME_COLORS, STAGE_COLORS, priorityColor, useLabels } from '../lib/applications'
import { formatDate } from '../lib/format'
import { CreateVariantModal } from './cv/CreateVariantModal'
import { CoverLetterGenerator } from './llm/CoverLetterGenerator'
import { SubmitButton } from './SubmitButton'
import { matchHint } from '../lib/match'
import { MatchBadge } from './MatchBadge'

export function ApplicationBadges({ v }: { v: VacancyItem }) {
  const labels = useLabels()
  return (
    <>
      {v.priority != null && (
        <Badge size="sm" variant="light" color={priorityColor(v.priority)}>приоритет: {labels.priority(v.priority)}</Badge>
      )}
      {v.stage && <Badge size="sm" variant="filled" color={STAGE_COLORS[v.stage] ?? 'gray'}>{labels.stage(v.stage)}</Badge>}
      {v.outcome && <Badge size="sm" variant="outline" color={OUTCOME_COLORS[v.outcome] ?? 'gray'}>{labels.outcome(v.outcome)}</Badge>}
      {v.other_application && (
        <Tooltip label="На дубль этой вакансии в другом источнике есть отклик">
          <Badge size="sm" variant="dot" color="blue">отклик в другом источнике</Badge>
        </Tooltip>
      )}
    </>
  )
}

/**
 * Notes over the feed card (spec 002 §4.2): not a modal; any action except a click on the text
 * closes it — a click elsewhere, scrolling, Esc, leaving the page.
 */
export function NotesPopover({ notes }: { notes: string }) {
  const [opened, setOpened] = useState(false)
  useEffect(() => {
    if (!opened) return
    const close = () => setOpened(false)
    window.addEventListener('scroll', close, { capture: true, passive: true })
    window.addEventListener('wheel', close, { passive: true })
    return () => {
      window.removeEventListener('scroll', close, { capture: true })
      window.removeEventListener('wheel', close)
    }
  }, [opened])
  return (
    <Popover opened={opened} onChange={setOpened} width={360} position="bottom-end" shadow="md" withArrow closeOnEscape closeOnClickOutside>
      <Popover.Target>
        <Tooltip label="Заметки" disabled={opened}>
          <ActionIcon size="sm" variant="subtle" color="yellow" onClick={() => setOpened((o) => !o)}>
            <IconNote size={16} />
          </ActionIcon>
        </Tooltip>
      </Popover.Target>
      <Popover.Dropdown>
        <Text size="sm" style={{ whiteSpace: 'pre-wrap', userSelect: 'text' }}>{notes}</Text>
      </Popover.Dropdown>
    </Popover>
  )
}

export function PrioritySelect({ vacancy }: { vacancy: VacancyDetail }) {
  const labels = useLabels()
  const mutate = useApplicationMutation()
  const levels = labels.catalog?.priorities ?? []
  const current = vacancy.priority
  const data = [
    ...levels.map((p) => ({ value: String(p.value), label: p.label })),
    // A value set through the API that has no level in the UI yet stays visible.
    ...(current != null && !levels.some((p) => p.value === current) ? [{ value: String(current), label: labels.priority(current) }] : []),
    { value: 'none', label: 'не задан' },
  ]
  return (
    <Group gap="xs">
      <Text size="sm" c="dimmed">Приоритет</Text>
      <SegmentedControl size="xs" data={data} value={current == null ? 'none' : String(current)}
        onChange={(v) => mutate.mutate({ path: `/vacancies/${vacancy.id}`, method: 'PATCH', json: { priority: v === 'none' ? null : Number(v) } })} />
    </Group>
  )
}

type ApplyProps = {
  vacancyId: number
  opened: boolean
  onClose: () => void
  onDone?: () => void
  /** The variant made for this vacancy, preselected (spec 009 §7). */
  variantId?: number
}

/** The resume is a variant (its PDF is stored as a snapshot) or a file. */
export function ApplyModal({ vacancyId, opened, onClose, onDone, variantId }: ApplyProps) {
  const allVariants = useCvVariants().data ?? []
  const matches = useCvMatches(vacancyId, opened).data
  const matchOf = new Map(matches?.variants.map((m) => [m.variant_id, m.match]) ?? [])
  // Best match first, unscored last; equal ones keep the list's order (spec 011 §6.6).
  const score = (id: number) => matchOf.get(id)?.score ?? -1
  const variants = [...allVariants].sort((a, b) => score(b.id) - score(a.id))
  const [source, setSource] = useState<'variant' | 'file'>('variant')
  const [variant, setVariant] = useState<string | null>(null)
  const [resume, setResume] = useState<File | null>(null)
  const [letter, setLetter] = useState('')
  const [generationId, setGenerationId] = useState<number | null>(null)
  const [generating, setGenerating] = useState(false)
  const mutate = useApplicationMutation()
  const chosen = variant ?? (variantId ? String(variantId) : null)
  const useVariant = source === 'variant' && variants.length > 0
  const chosenVariant = variants.find((v) => String(v.id) === chosen)
  const chosenMatch = chosenVariant ? (matchOf.get(chosenVariant.id) ?? null) : null
  const submit = () => {
    const body = new FormData()
    if (useVariant) body.append('cv_variant_id', chosen!)
    else body.append('resume', resume!)
    body.append('cover_letter', letter)
    if (generationId !== null && letter.trim()) body.append('generation_id', String(generationId))
    mutate.mutate({ path: `/vacancies/${vacancyId}/application`, method: 'POST', body }, {
      onSuccess: () => {
        setResume(null)
        setVariant(null)
        setLetter('')
        setGenerationId(null)
        onDone?.()
        onClose()
      },
    })
  }
  return (
    <Modal opened={opened} onClose={onClose} title="Отклик" size="lg">
      <Stack gap="sm">
        {variants.length > 0 && (
          <SegmentedControl size="xs" value={source} onChange={(v) => setSource(v as 'variant' | 'file')}
            data={[{ value: 'variant', label: 'Вариант резюме' }, { value: 'file', label: 'Файл' }]} />
        )}
        {useVariant ? (
          <Select label="Резюме" required searchable value={chosen} onChange={setVariant} leftSection={<IconFileCv size={16} />}
            description="К отклику сохранится PDF варианта — дальнейшие правки варианта его не изменят"
            data={variants.map((v) => ({
              value: String(v.id),
              label: `${v.name} (${v.lang.toUpperCase()})${v.errors ? ' — есть ошибки' : ''}`,
              disabled: v.errors > 0,
            }))}
            renderOption={({ option }) => (
              <Group gap="xs" wrap="nowrap" justify="space-between" w="100%">
                <Text size="sm">{option.label}</Text>
                <MatchBadge match={matchOf.get(Number(option.value)) ?? null} tooltip={false} />
              </Group>
            )} />
        ) : (
          <FileInput label="Резюме" required clearable placeholder="PDF, DOC, DOCX, ODT, RTF, TXT, MD — до 10 МБ"
            accept=".pdf,.doc,.docx,.odt,.rtf,.txt,.md" leftSection={<IconFileText size={16} />} value={resume} onChange={setResume} />
        )}
        {useVariant && (chosenMatch || matches?.profile) && (
          <Group gap="xs" justify="space-between" align="flex-start" wrap="nowrap">
            {chosenMatch ? (
              <Group gap="xs" wrap="nowrap" align="flex-start">
                <MatchBadge match={chosenMatch} tooltip={false} />
                <Text size="xs" c="dimmed" style={{ whiteSpace: 'pre-line' }}>{matchHint(chosenMatch)}</Text>
              </Group>
            ) : <span />}
            {matches?.profile && (
              <Tooltip label={matchHint(matches.profile)} multiline maw={360} style={{ whiteSpace: 'pre-line' }}>
                <Text size="xs" c="dimmed" style={{ flexShrink: 0 }}>профиль: навыки {matches.profile.score}%</Text>
              </Tooltip>
            )}
          </Group>
        )}
        <Stack gap={4}>
          <Text size="sm" fw={500}>Сопроводительное письмо</Text>
          {opened && (
            <CoverLetterGenerator vacancyId={vacancyId} letter={letter} setLetter={setLetter} onGeneration={setGenerationId} onBusy={setGenerating}
              resume={{
                mode: useVariant ? 'variant' : 'file',
                variantId: useVariant ? chosen : null,
                variantLang: useVariant && chosenVariant ? (chosenVariant.lang as 'ru' | 'en') : null,
                variantErrors: !!chosenVariant && chosenVariant.errors > 0,
                file: useVariant ? null : resume,
              }} />
          )}
          <Textarea aria-label="Сопроводительное письмо" autosize minRows={6} resize="vertical" value={letter} readOnly={generating}
            onChange={(e) => setLetter(e.currentTarget.value)} />
        </Stack>
        <Group justify="flex-end">
          <Button variant="subtle" onClick={onClose}>Отмена</Button>
          <SubmitButton disabled={(useVariant ? !chosen : !resume) || generating} loading={mutate.isPending} onClick={submit}>Откликнуться</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}

export interface ChangeRequest {
  kind: 'stage' | 'outcome'
  value?: string | null // preselected (e.g. the board column a card was dropped on)
}

interface ChangeProps {
  vacancyId: number
  current: { stage: string; outcome: string | null }
  request: ChangeRequest | null
  onClose: () => void
  onDone?: () => void
}

/** Stage / outcome change with a required comment (spec 002 §3 p.2-3). */
export function ChangeModal(props: ChangeProps) {
  // Mounted per request: the form starts empty (or preselected) every time.
  return props.request ? <ChangeForm {...props} request={props.request} /> : null
}

function ChangeForm({ vacancyId, current, request, onClose, onDone }: ChangeProps & { request: ChangeRequest }) {
  const labels = useLabels()
  const mutate = useApplicationMutation()
  const [value, setValue] = useState<string | null>(request.value === undefined ? null : (request.value ?? 'none'))
  const [comment, setComment] = useState('')
  const isStage = request.kind === 'stage'
  const options = isStage
    ? (labels.catalog?.stages ?? []).filter((s) => s.value !== current.stage)
    : [
        ...(labels.catalog?.outcomes ?? []).filter((o) => o.value !== current.outcome),
        ...(current.outcome ? [{ value: 'none', label: 'сбросить итог' }] : []),
      ]
  const submit = () =>
    mutate.mutate(
      {
        path: `/vacancies/${vacancyId}/application/${request.kind}`,
        method: 'POST',
        json: isStage ? { stage: value, comment } : { outcome: value === 'none' ? null : value, comment },
      },
      { onSuccess: () => (onDone?.(), onClose()) },
    )
  return (
    <Modal opened onClose={onClose} title={isStage ? 'Смена этапа' : 'Итог'}>
      <Stack gap="sm">
        <Select label={isStage ? 'Этап' : 'Итог'} data={options.map((o) => ({ value: o.value, label: o.label }))} value={value} onChange={setValue} allowDeselect={false} />
        <Textarea label={isStage ? 'Комментарий' : 'Причина'} required autosize minRows={3} value={comment}
          placeholder={isStage && value === 'other' ? 'Что это за этап' : undefined}
          onChange={(e) => setComment(e.currentTarget.value)} data-autofocus />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={onClose}>Отмена</Button>
          <SubmitButton disabled={!value || !comment.trim()} loading={mutate.isPending} onClick={submit}>Сохранить</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}

function eventText(e: ApplicationEvent, labels: ReturnType<typeof useLabels>): string {
  if (e.kind === 'applied') return 'Отклик'
  if (e.kind === 'stage') return `Этап: ${labels.stage(e.from_value ?? '')} → ${labels.stage(e.to_value ?? '')}`
  if (e.to_value === null) return `Итог сброшен (был: ${labels.outcome(e.from_value ?? '')})`
  return `Итог: ${labels.outcome(e.to_value)}`
}

function formatSize(bytes: number): string {
  return bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} МБ` : `${Math.ceil(bytes / 1024)} КБ`
}

export function ApplicationBlock({ vacancy }: { vacancy: VacancyDetail }) {
  const labels = useLabels()
  const mutate = useApplicationMutation()
  const [applying, setApplying] = useState(false)
  const [creatingCv, setCreatingCv] = useState(false)
  const [change, setChange] = useState<ChangeRequest | null>(null)
  const app = vacancy.application
  const company = typeof vacancy.metadata.company === 'string' ? vacancy.metadata.company : null
  const base = `/vacancies/${vacancy.id}/application`

  const confirmCancel = () =>
    modals.openConfirmModal({
      title: 'Отменить отклик?',
      children: <Text size="sm">Отклик, сопроводительное и файл резюме будут удалены.</Text>,
      labels: { confirm: 'Отменить отклик', cancel: 'Назад' },
      confirmProps: { color: 'red' },
      onConfirm: () => mutate.mutate({ path: base, method: 'DELETE' }),
    })

  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Title order={5}>Отклик</Title>
        {!app && (
          <Button size="xs" leftSection={<IconSend size={14} />} onClick={() => setApplying(true)}>Откликнуться</Button>
        )}
      </Group>
      <Group gap="xs" mb="xs">
        <Text size="sm" c="dimmed">Резюме под вакансию:</Text>
        {vacancy.cv_variants.map((v) => (
          <Anchor key={v.id} component={Link} to={`/cv/${v.id}`} size="sm">{v.name}</Anchor>
        ))}
        <Button size="compact-xs" variant="subtle" leftSection={<IconPlus size={12} />} onClick={() => setCreatingCv(true)}>
          {vacancy.cv_variants.length ? 'ещё' : 'создать'}
        </Button>
      </Group>
      {!app ? (
        <Text size="sm" c="dimmed">Отклика ещё нет. Этап и итог можно указать после отклика.</Text>
      ) : (
        <Stack gap="sm">
          <Group gap="xs">
            <Badge color={STAGE_COLORS[app.stage] ?? 'gray'}>{labels.stage(app.stage)}</Badge>
            {app.outcome && <Badge variant="outline" color={OUTCOME_COLORS[app.outcome] ?? 'gray'}>{labels.outcome(app.outcome)}</Badge>}
            <Text size="xs" c="dimmed">откликнулся {formatDate(app.applied_at)}</Text>
          </Group>
          <Group gap="xs">
            <Button size="xs" variant="light" onClick={() => setChange({ kind: 'stage' })}>Сменить этап</Button>
            <Button size="xs" variant="light" onClick={() => setChange({ kind: 'outcome' })}>{app.outcome ? 'Сменить итог' : 'Указать итог'}</Button>
            {app.can_cancel && <Button size="xs" variant="subtle" color="red" onClick={confirmCancel}>Отменить отклик</Button>}
          </Group>
          <Group gap={6}>
            <IconFileText size={16} />
            <Anchor size="sm" href={`/api${base}/resume`}>{app.resume.name}</Anchor>
            <Text size="xs" c="dimmed">{formatSize(app.resume.size)}</Text>
            {app.resume.source_name && (
              <Anchor size="xs" href={`/api${base}/resume-source`} title="Исходник, из которого собран PDF">
                исходник ({app.resume.source_name.split('.').pop()})
              </Anchor>
            )}
            {app.cv_variant && (
              <Text size="xs" c="dimmed">
                снимок варианта <Anchor component={Link} to={`/cv/${app.cv_variant.id}`} size="xs">{app.cv_variant.name}</Anchor>
              </Text>
            )}
          </Group>
          {app.cover_letter && (
            <div>
              <Text size="xs" c="dimmed">Сопроводительное</Text>
              <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{app.cover_letter}</Text>
            </div>
          )}
          <Timeline active={app.events.length - 1} bulletSize={14} lineWidth={2}>
            {app.events.map((e) => (
              <Timeline.Item key={e.id} title={<Text size="sm" fw={500}>{eventText(e, labels)}</Text>}>
                {e.comment && <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>{e.comment}</Text>}
                <Text size="xs" c="dimmed">{formatDate(e.created_at)}</Text>
              </Timeline.Item>
            ))}
          </Timeline>
        </Stack>
      )}
      <ApplyModal vacancyId={vacancy.id} opened={applying} onClose={() => setApplying(false)} variantId={vacancy.cv_variants[0]?.id} />
      <CreateVariantModal opened={creatingCv} onClose={() => setCreatingCv(false)}
        vacancy={{ id: vacancy.id, name: company ? `${company} — ${vacancy.title}` : vacancy.title }} />
      {app && <ChangeModal vacancyId={vacancy.id} current={app} request={change} onClose={() => setChange(null)} />}
    </Card>
  )
}

/** Render with `key={vacancy.notes}`: the draft restarts from the saved text after a save. */
export function NotesEditor({ vacancy }: { vacancy: VacancyDetail }) {
  const mutate = useApplicationMutation()
  const [draft, setDraft] = useState(vacancy.notes)
  const [saved, setSaved] = useState(vacancy.notes)
  if (vacancy.notes !== saved) {
    // Changed on the server (e.g. merged on linking, spec 002 §3 p.8): follow it unless edited.
    setSaved(vacancy.notes)
    if (draft === saved) setDraft(vacancy.notes)
  }
  const dirty = draft !== vacancy.notes
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Title order={5}>Заметки</Title>
        {dirty && (
          <Group gap="xs">
            <Button size="compact-xs" variant="subtle" onClick={() => setDraft(vacancy.notes)}>Отмена</Button>
            <Button size="compact-xs" loading={mutate.isPending}
              onClick={() => mutate.mutate({ path: `/vacancies/${vacancy.id}`, method: 'PATCH', json: { notes: draft } })}>
              Сохранить
            </Button>
          </Group>
        )}
      </Group>
      <Textarea autosize minRows={3} maxRows={20} placeholder="Свои заметки по вакансии" value={draft} onChange={(e) => setDraft(e.currentTarget.value)} />
    </Card>
  )
}
