import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Box,
  Button,
  Card,
  Collapse,
  Group,
  Progress,
  Slider,
  Stack,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import {
  IconArrowBackUp,
  IconArrowForwardUp,
  IconArrowsDiff,
  IconCheck,
  IconChecks,
  IconExternalLink,
  IconEye,
  IconEyeOff,
  IconLink,
  IconLinkOff,
  IconPencil,
  IconStar,
  IconStarFilled,
  IconTrash,
  IconX,
} from '@tabler/icons-react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useEffectEvent, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { api } from '../api/client'
import { keys, useCvDocuments, useCvMatches, useCvVariants, useDeleteVacancy, useFields, useInvalidateVacancies, useSettings, useSimilar, useVacancy } from '../api/hooks'
import type { FieldOut, VacancyDetail } from '../api/types'
import { ApplicationBadges, ApplicationBlock, NotesEditor, PrioritySelect } from '../components/Application'
import { InterviewBlock } from '../components/interview/InterviewBlock'
import { CompanyBlock } from '../components/Company'
import { confirmDeleteVacancy } from '../components/DeleteVacancy'
import { HideModal } from '../components/HideModal'
import { HideStateBadges, ReturnedNote } from '../components/HideReasons'
import { HISTORY_ID, VacancyHistory } from '../components/VacancyHistory'
import { MatchBadge } from '../components/MatchBadge'
import { MetadataTable } from '../components/MetadataTable'
import { PickableDescription, PickerProvider, usePicker } from '../components/Picker'
import { SALARY_KEYS, confirmUnlink, offerApplyToPosition } from '../components/Positions'
import { PageHeader } from '../components/PageHeader'
import { RefreshButton } from '../components/RefreshButton'
import { SplitView } from '../components/SplitView'
import { DeadlineText, MetaBadges } from '../components/VacancyCard'
import { PLATFORM_LABELS, formatDate, formatSalary } from '../lib/format'
import { formatPlaces, usePlaceIndex } from '../lib/places'
import type { FieldState, FieldStates, Step } from '../lib/history'
import { dialogOpen } from '../lib/dialogs'
import { fieldState, record, takeRedo, takeUndo, useHistory } from '../lib/history'
import { QueryStatus } from '../components/QueryStatus'

function useVacancyMutation(id: number) {
  const qc = useQueryClient()
  const invalidate = useInvalidateVacancies()
  return useMutation({
    mutationFn: ({ path, method, json }: { path: string; method: string; json?: unknown }) =>
      api<VacancyDetail>(path, { method, json }),
    onSuccess: (data) => {
      // Group actions may return another member's card: only cache our own.
      if (data?.id === id) qc.setQueryData(keys.vacancy(id), data)
      invalidate()
    },
  })
}

/**
 * The skill match next to the title (spec 011 §6.6, B72): by the feed's «Ранжировать по» the page
 * was opened with (`rank_by` / `rank_document` in its address), otherwise — or if that resume is
 * gone — by the profile.
 */
function VacancyMatch({ vacancyId }: { vacancyId: number }) {
  const [params] = useSearchParams()
  const matches = useCvMatches(vacancyId).data
  const rankBy = Number(params.get('rank_by')) || null
  const rankDocument = Number(params.get('rank_document')) || null
  const variants = useCvVariants().data
  const documents = useCvDocuments(rankDocument !== null).data
  if (!matches) return null
  const document = rankDocument !== null ? matches.documents.find((m) => m.document_id === rankDocument) : undefined
  const variant = rankBy !== null ? matches.variants.find((m) => m.variant_id === rankBy) : undefined
  const [match, by] = document
    ? [document.match, `по документу «${documents?.find((d) => d.id === rankDocument)?.name ?? rankDocument}»`]
    : variant
      ? [variant.match, `по варианту «${variants?.find((x) => x.id === rankBy)?.name ?? rankBy}»`]
      : [matches.profile, 'по профилю']
  return <MatchBadge match={match} by={by} />
}

function TitleEditor({ vacancy, onSave, onReset }: { vacancy: VacancyDetail; onSave: (t: string) => void; onReset: () => void }) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(vacancy.title)
  const overridden = 'title' in vacancy.manual_metadata
  if (editing) {
    return (
      <Group gap="xs" wrap="nowrap">
        <TextInput flex={1} value={title} onChange={(e) => setTitle(e.currentTarget.value)} autoFocus
          onKeyDown={(e) => e.key === 'Enter' && title.trim() && (onSave(title), setEditing(false))} />
        <Button size="xs" disabled={!title.trim()} onClick={() => (onSave(title), setEditing(false))}>Сохранить</Button>
        <Button size="xs" variant="subtle" onClick={() => setEditing(false)}>Отмена</Button>
      </Group>
    )
  }
  return (
    <Group gap="xs" wrap="nowrap">
      <Title order={4} lineClamp={1} title={vacancy.title}>{vacancy.title}</Title>
      <VacancyMatch vacancyId={vacancy.id} />
      <Tooltip label="Изменить заголовок"><ActionIcon variant="subtle" onClick={() => (setTitle(vacancy.title), setEditing(true))}><IconPencil size={16} /></ActionIcon></Tooltip>
      {overridden && (
        <Tooltip label={`Вернуть заголовок с площадки: «${vacancy.platform_title}»`}>
          <ActionIcon variant="subtle" color="orange" onClick={onReset}><IconArrowBackUp size={16} /></ActionIcon>
        </Tooltip>
      )}
    </Group>
  )
}

function Description({ html, text }: { html: string | null; text: string | null }) {
  return html ? (
    <div className="description" dangerouslySetInnerHTML={{ __html: html }} />
  ) : (
    <Text className="description plain-text" size="sm">{text || 'Описание недоступно'}</Text>
  )
}

/** Description with a manual override (spec §5.3 p.5): edit, show the platform's original, reset. */
function DescriptionCard({ vacancy, onSave, onReset }: {
  vacancy: VacancyDetail
  onSave: (text: string) => Promise<unknown>
  onReset: () => Promise<unknown>
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const [showOriginal, setShowOriginal] = useState(false)
  const overridden = 'description_text' in vacancy.manual_metadata
  if (draft !== null) {
    return (
      <Card withBorder>
        <Stack gap="xs">
          <Textarea autosize minRows={10} maxRows={40} value={draft} onChange={(e) => setDraft(e.currentTarget.value)} autoFocus />
          <Group gap="xs">
            <Button size="xs" disabled={!draft.trim()} onClick={() => onSave(draft).then(() => setDraft(null))}>Сохранить</Button>
            <Button size="xs" variant="subtle" onClick={() => setDraft(null)}>Отмена</Button>
          </Group>
        </Stack>
      </Card>
    )
  }
  return (
    <Card withBorder>
      <Group gap="xs" justify="flex-end" mb="xs">
        {overridden && <Badge size="sm" variant="light" color="orange" mr="auto">{showOriginal ? 'оригинал с площадки' : 'изменено вручную'}</Badge>}
        {overridden && (
          <Button size="compact-xs" variant="subtle" onClick={() => setShowOriginal((x) => !x)}>
            {showOriginal ? 'Показать изменённое' : 'Показать оригинал'}
          </Button>
        )}
        <Tooltip label="Изменить описание">
          <ActionIcon variant="subtle" onClick={() => setDraft(vacancy.description_text)}><IconPencil size={16} /></ActionIcon>
        </Tooltip>
        {overridden && (
          <Tooltip label="Вернуть описание с площадки">
            <ActionIcon variant="subtle" color="orange" onClick={() => onReset().then(() => setShowOriginal(false))}><IconArrowBackUp size={16} /></ActionIcon>
          </Tooltip>
        )}
      </Group>
      <PickableDescription contentKey={`${vacancy.id}:${overridden && showOriginal}:${vacancy.description_text}`}>
        {overridden && showOriginal ? (
          <Description html={vacancy.platform_description_html} text={vacancy.platform_description_text} />
        ) : (
          <Description html={vacancy.description_html} text={vacancy.description_text} />
        )}
      </PickableDescription>
    </Card>
  )
}

/** `497`, `#497` or a pasted link `.../vacancies/497` -> 497. */
function parseVacancyId(value: string): number | null {
  const match = value.trim().match(/^(?:.*\/vacancies\/|#)?(\d+)\/?$/)
  return match ? Number(match[1]) : null
}

function LinkById({ vacancyId, onLink }: { vacancyId: number; onLink: (otherId: number) => void }) {
  const [value, setValue] = useState('')
  const otherId = parseVacancyId(value)
  const valid = otherId !== null && otherId !== vacancyId
  const submit = () => {
    if (!valid) return
    onLink(otherId)
    setValue('')
  }
  return (
    <Group gap="xs" mt="sm" wrap="nowrap" align="start">
      <TextInput size="xs" flex={1} placeholder="id или ссылка на вакансию, напр. 497" value={value}
        onChange={(e) => setValue(e.currentTarget.value)} onKeyDown={(e) => e.key === 'Enter' && submit()}
        error={value.trim() && !valid ? (otherId === null ? 'не похоже на id' : 'это эта же вакансия') : null} />
      <Button size="xs" variant="light" leftSection={<IconLink size={14} />} disabled={!valid} onClick={submit}>
        Слинковать по id
      </Button>
    </Group>
  )
}

function SimilarBlock({ vacancy, onLink }: { vacancy: VacancyDetail; onLink: (otherId: number) => void }) {
  const settings = useSettings()
  const defaultThreshold = settings.data?.effective.dedup?.similarity_threshold ?? 0.6
  const [threshold, setThreshold] = useState<number | undefined>(undefined)
  const similar = useSimilar(vacancy.id, threshold)
  const places = usePlaceIndex()
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Title order={5}>Похожие вакансии</Title>
        <Group gap="xs" w={240}>
          <Text size="xs" c="dimmed">порог</Text>
          <Slider flex={1} min={0.1} max={1} step={0.05} size="sm" value={threshold ?? defaultThreshold}
            onChangeEnd={setThreshold} label={(v) => `${Math.round(v * 100)}%`} />
        </Group>
      </Group>
      {similar.data === undefined && <QueryStatus query={similar} size="sm" py="xs" />}
      {similar.data?.length === 0 && <Text size="sm" c="dimmed">Нет вакансий выше порога</Text>}
      <Stack gap="xs">
        {similar.data?.map(({ vacancy: v, similarity }) => (
          <Group key={v.id} wrap="nowrap" justify="space-between">
            <Stack gap={0} style={{ minWidth: 0 }}>
              <Anchor component={Link} to={`/vacancies/${v.id}`} size="sm" lineClamp={1}>{v.title}</Anchor>
              <Text size="xs" c="dimmed" lineClamp={1}>
                {[v.source_name, v.company, formatPlaces(v.metadata.place, v.metadata.location, places), formatSalary(v.metadata)]
                  .filter(Boolean).join(' · ')}
                {v.group_size > 1 ? ` · в группе из ${v.group_size}` : ''}
                {v.hidden && <HiddenMark />}
              </Text>
            </Stack>
            <Group gap="xs" wrap="nowrap">
              <Tooltip label="Сравнить: текст и свойства, превью слияния">
                <ActionIcon variant="subtle" component={Link} to={`/compare?ids=${vacancy.id},${v.id}`}><IconArrowsDiff size={16} /></ActionIcon>
              </Tooltip>
              <Tooltip label="Похожесть текста">
                <Stack gap={2} w={70}>
                  <Text size="xs" ta="right">{Math.round(similarity * 100)}%</Text>
                  <Progress size="xs" value={similarity * 100} color={similarity > 0.8 ? 'red' : undefined} />
                </Stack>
              </Tooltip>
              <Button size="xs" variant="light" leftSection={<IconLink size={14} />} onClick={() => onLink(v.id)}>
                Слинковать
              </Button>
            </Group>
          </Group>
        ))}
      </Stack>
      <LinkById vacancyId={vacancy.id} onLink={onLink} />
    </Card>
  )
}

/** Spec 005: the data comes from the platform page the post links to; the post on demand. */
function FollowedNote({ vacancy }: { vacancy: VacancyDetail }) {
  const [opened, { toggle }] = useDisclosure(false)
  return (
    <Alert variant="light" color="cyan" p="xs">
      <Group gap="xs">
        <Text size="sm">
          Данные с{' '}
          <Anchor href={vacancy.followed_url!} target="_blank" rel="noopener noreferrer" size="sm">
            {PLATFORM_LABELS[vacancy.followed_platform ?? ''] ?? vacancy.followed_url}
          </Anchor>
          {' '}— по ссылке из поста
        </Text>
        {vacancy.post_text && <Button size="compact-xs" variant="subtle" onClick={toggle}>{opened ? 'Скрыть пост' : 'Показать пост'}</Button>}
      </Group>
      <Collapse expanded={opened}>
        <Text size="sm" mt="xs" style={{ whiteSpace: 'pre-wrap' }}>{vacancy.post_text}</Text>
      </Collapse>
    </Alert>
  )
}

/** Linking with a hidden vacancy hides the current one too (spec 002 §3 p.8). */
function HiddenMark() {
  return <Text span c="yellow.7" fw={500}> · скрыта</Text>
}

function GroupBlock({ vacancy, onUnlink, onCanonical, onConfirm, onReject, onConfirmAll }: {
  vacancy: VacancyDetail
  onUnlink: (id: number, keepValues: boolean) => void
  onCanonical: (id: number) => void
  onConfirm: (id: number) => void
  onReject: (id: number) => void
  onConfirmAll: () => void
}) {
  const places = usePlaceIndex()
  if (!vacancy.group.length) return null
  const pending = vacancy.group.filter((m) => m.link_pending).length
  const meta = (m: VacancyDetail['group'][number]) =>
    [m.source_name, m.company, formatPlaces(m.place, m.location, places), m.published_at && formatDate(m.published_at)]
      .filter(Boolean).join(' · ')
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Group gap="xs">
          <Title order={5}>Слинкованные дубли ({vacancy.group.length})</Title>
          {vacancy.group_conflicts > 0 && (
            <Tooltip label="Свойства вакансий расходятся — разрешите на экране сравнения">
              <Badge color="red" variant="light" component={Link} style={{ cursor: 'pointer' }}
                to={`/compare?ids=${vacancy.id},${vacancy.group.find((m) => m.id !== vacancy.id)?.id}`}>
                конфликтов: {vacancy.group_conflicts}
              </Badge>
            </Tooltip>
          )}
        </Group>
        {pending > 1 && (
          <Button size="compact-xs" variant="light" leftSection={<IconChecks size={14} />} onClick={onConfirmAll}>Подтвердить все</Button>
        )}
      </Group>
      <Stack gap="xs">
        {vacancy.group.map((m) => (
          <Group key={m.id} justify="space-between" wrap="nowrap">
            <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
              <Tooltip label={m.is_canonical ? 'Основная — показывается в общей ленте' : 'Сделать основной'}>
                <ActionIcon variant="subtle" color="yellow" onClick={() => !m.is_canonical && onCanonical(m.id)}>
                  {m.is_canonical ? <IconStarFilled size={16} /> : <IconStar size={16} />}
                </ActionIcon>
              </Tooltip>
              <Stack gap={0} style={{ minWidth: 0 }}>
                {/* Cut lines show in full on hover; the link status and «скрыта» are never cut (§8.0). */}
                <Tooltip label={m.title} multiline maw={480} openDelay={500}>
                  {m.id === vacancy.id ? (
                    <Text size="sm" fw={600} truncate>{m.title} (эта)</Text>
                  ) : (
                    <Anchor component={Link} to={`/vacancies/${m.id}`} size="sm" truncate>{m.title}</Anchor>
                  )}
                </Tooltip>
                <Group gap={0} wrap="nowrap" style={{ minWidth: 0 }}>
                  {(m.link_pending || m.hidden) && (
                    <Text size="xs" style={{ flexShrink: 0, whiteSpace: 'nowrap' }}>
                      {m.link_pending && (
                        <Text span c="orange.7" fw={500}>
                          не подтверждена{m.link_score != null && `, ${Math.round(m.link_score * 100)}%`}
                        </Text>
                      )}
                      {m.hidden && (m.link_pending ? <HiddenMark /> : <Text span c="yellow.7" fw={500}>скрыта</Text>)}
                      <Text span c="dimmed" mx={4}>·</Text>
                    </Text>
                  )}
                  <Tooltip label={meta(m)} multiline maw={480} openDelay={500}>
                    <Text size="xs" c="dimmed" truncate style={{ minWidth: 0 }}>{meta(m)}</Text>
                  </Tooltip>
                </Group>
              </Stack>
            </Group>
            <Group gap={4} wrap="nowrap">
            {m.id !== vacancy.id && (
              <Tooltip label="Сравнить с этой вакансией">
                <ActionIcon variant="subtle" component={Link} to={`/compare?ids=${vacancy.id},${m.id}`}><IconArrowsDiff size={16} /></ActionIcon>
              </Tooltip>
            )}
            {m.link_pending ? (
              <Group gap={4} wrap="nowrap">
                <Tooltip label="Подтвердить: это дубль">
                  <ActionIcon variant="light" color="green" onClick={() => onConfirm(m.id)}><IconCheck size={16} /></ActionIcon>
                </Tooltip>
                <Tooltip label="Не дубль: убрать из группы и больше не линковать автоматически">
                  <ActionIcon variant="light" color="red" onClick={() => onReject(m.id)}><IconX size={16} /></ActionIcon>
                </Tooltip>
              </Group>
            ) : (
              <Tooltip label="Отлинковать из группы">
                <ActionIcon variant="subtle" color="gray" onClick={() => confirmUnlink((keep) => onUnlink(m.id, keep))}><IconLinkOff size={16} /></ActionIcon>
              </Tooltip>
            )}
            </Group>
          </Group>
        ))}
      </Stack>
    </Card>
  )
}

/** Undo / redo of property edits (spec 008 §6): buttons by «Метаданные» and Ctrl+Z / Ctrl+Shift+Z. */
function UndoButtons({ vacancyId, fields, onApply }: { vacancyId: number; fields: FieldOut[]; onApply: (states: FieldStates) => Promise<unknown> }) {
  const { undo, redo } = useHistory(vacancyId)
  const editing = usePicker()?.editing
  const [busy, setBusy] = useState(false)
  const label = ({ after }: Step) => {
    const field = Object.keys(after)[0]
    if (field === 'title') return 'заголовок'
    if (field === 'description_text') return 'описание'
    if (SALARY_KEYS.includes(field)) return 'зарплата'
    return (fields.find((f) => f.name === field)?.label ?? field).toLowerCase()
  }
  const run = async (take: (id: number) => Step | null, which: 'before' | 'after') => {
    if (busy || editing) return
    const step = take(vacancyId)
    if (!step) return
    setBusy(true)
    try {
      await onApply(step[which])
    } finally {
      setBusy(false)
    }
  }
  const undoLast = () => run(takeUndo, 'before')
  const redoLast = () => run(takeRedo, 'after')
  // By the key's position, not the layout: Ctrl+Z works with the Russian layout too.
  const onKey = useEffectEvent((e: KeyboardEvent) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey || dialogOpen()) return
    if ((e.target as HTMLElement | null)?.closest('input, textarea, select, [contenteditable="true"]')) return
    if (e.code === 'KeyZ' && !e.shiftKey) {
      e.preventDefault()
      undoLast()
    } else if ((e.code === 'KeyZ' && e.shiftKey) || e.code === 'KeyY') {
      e.preventDefault()
      redoLast()
    }
  })
  useEffect(() => {
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  const last = undo.at(-1)
  const next = redo.at(-1)
  return (
    <Group gap={2}>
      <Tooltip label={last ? `Отменить: ${label(last)} (Ctrl+Z)` : 'Нечего отменять'}>
        <ActionIcon size="sm" variant="subtle" disabled={!last || !!editing} loading={busy} onClick={undoLast}><IconArrowBackUp size={16} /></ActionIcon>
      </Tooltip>
      <Tooltip label={next ? `Повторить: ${label(next)} (Ctrl+Shift+Z)` : 'Нечего повторять'}>
        <ActionIcon size="sm" variant="subtle" disabled={!next || !!editing} onClick={redoLast}><IconArrowForwardUp size={16} /></ActionIcon>
      </Tooltip>
    </Group>
  )
}

export function VacancyPage() {
  return (
    <PickerProvider>
      <VacancyCard />
    </PickerProvider>
  )
}

function VacancyCard() {
  const id = Number(useParams().id)
  const navigate = useNavigate()
  const vacancy = useVacancy(id)
  const fields = useFields()
  const mutate = useVacancyMutation(id)
  const [hiding, hidingHandlers] = useDisclosure()
  const remove = useDeleteVacancy()
  const invalidate = useInvalidateVacancies()

  if (vacancy.data === undefined) return <QueryStatus query={vacancy} />
  const v = vacancy.data
  const salary = formatSalary(v.metadata)

  // A linked vacancy's edit may be taken for the position (spec 006 §3.4).
  const offer = (name: string) => (detail: VacancyDetail) => offerApplyToPosition(detail, name, invalidate)
  const apply = (states: FieldStates) => {
    const entries = Object.entries(states)
    const json = {
      set: Object.fromEntries(entries.flatMap(([name, state]) => (state.manual ? [[name, state.value]] : []))),
      reset: entries.filter(([, state]) => !state.manual).map(([name]) => name),
    }
    return mutate.mutateAsync({ path: `/vacancies/${id}/metadata`, method: 'PATCH', json }).then(offer(entries[0][0]))
  }
  // Every edit goes to the undo history (spec 008 §6).
  const edit = (after: FieldStates) => {
    const before = Object.fromEntries(Object.keys(after).map((name) => [name, fieldState(v.manual_metadata, name)]))
    return apply(after).then(() => record(id, { before, after }))
  }
  const patchFields = (set: Record<string, unknown>, reset: string[]) =>
    edit({
      ...Object.fromEntries(Object.entries(set).map(([name, value]): [string, FieldState] => [name, { manual: true, value }])),
      ...Object.fromEntries(reset.map((name): [string, FieldState] => [name, { manual: false }])),
    })
  const setField = (name: string, value: unknown) => patchFields({ [name]: value }, [])
  const resetField = (name: string) => patchFields({}, [name])
  const groupAction = (path: string, method: string, json?: unknown) => mutate.mutate({ path, method, json })

  // A vacancy opened in a new tab has no page behind it in this tab (the router's first entry is
  // 0): «Назад» would lead out of the app, so the way back is the common feed filtered by its
  // company (spec 001 §8.1); without a company in the registry — just the common feed.
  const leaveAfterDelete = () => {
    if ((window.history.state?.idx ?? 0) > 0) navigate(-1)
    else navigate(v.company_id === null ? '/' : `/?company=${v.company_id}`, { replace: true })
  }
  const confirmDelete = () =>
    confirmDeleteVacancy({
      manual: v.platform === 'manual',
      ownApplication: v.application?.vacancy_id === v.id,
      inGroup: v.group.length > 1,
      onConfirm: (exclude) => remove.mutate({ id: v.id, exclude, manual: v.platform === 'manual' }, { onSuccess: leaveAfterDelete }),
    })

  return (
    <SplitView className="vacancy-split">
      <Box className="vacancy-split-main">
        <Stack gap="sm">
          <PageHeader title={v.title}>
            <TitleEditor key={v.id} vacancy={v} onSave={(t) => setField('title', t)} onReset={() => resetField('title')} />
          </PageHeader>
          <Group gap="xs">
            {v.company ? <Text fw={600}>{v.company}</Text> : null}
            {salary && <Text c="green.7" fw={600}>{salary}</Text>}
            <MetaBadges md={v.metadata} />
            {v.is_archived && <Badge color="gray">архив</Badge>}
            {v.hidden && !v.hide_reasons.length && <Badge color="gray">скрыта</Badge>}
            <HideStateBadges v={v} returned={false} />
            <ApplicationBadges v={v} />
          </Group>
          <PrioritySelect vacancy={v} />
          <Group gap="md">
            <Text size="sm" c="dimmed">
              <Anchor component={Link} to={`/feed/${v.source_id}`} size="sm" title="Лента источника">{v.source_name}</Anchor>
              {` · опубликовано ${formatDate(v.published_at)} · найдено ${formatDate(v.first_seen_at)}`}
              {v.edited_at && (
                <>
                  {' · '}
                  <Anchor size="sm" href={`#${HISTORY_ID}`} title="История на площадке"
                    onClick={(e) => { e.preventDefault(); document.getElementById(HISTORY_ID)?.scrollIntoView({ behavior: 'smooth' }) }}>
                    изменена работодателем {formatDate(v.edited_at)}
                  </Anchor>
                </>
              )}
            </Text>
            <DeadlineText v={v} />
            {v.url && (
              <Anchor href={v.url} target="_blank" rel="noopener noreferrer" size="sm">
                <Group gap={4}>Открыть оригинал <IconExternalLink size={14} /></Group>
              </Anchor>
            )}
          </Group>
          <Group gap="xs">
            <Button size="xs" variant="default" leftSection={v.hidden ? <IconEye size={14} /> : <IconEyeOff size={14} />}
              onClick={() => (v.hidden ? mutate.mutate({ path: `/vacancies/${id}`, method: 'PATCH', json: { hidden: false } }) : hidingHandlers.open())}>
              {v.hidden ? 'Показать в лентах' : 'Скрыть'}
            </Button>
            {v.hidden && (
              <Button size="xs" variant="subtle" onClick={hidingHandlers.open}>
                {v.hide_reasons.length ? 'Изменить причины' : 'Указать причины'}
              </Button>
            )}
            {(v.platform !== 'manual' || v.added_by_link) && <RefreshButton vacancyId={id} />}
            <Button size="xs" variant="subtle" color="red" leftSection={<IconTrash size={14} />} onClick={confirmDelete} loading={remove.isPending}>
              Удалить
            </Button>
          </Group>
          <HideModal vacancy={v} opened={hiding} onClose={hidingHandlers.close} />
          <ReturnedNote v={v} />
          {v.followed_url && <FollowedNote vacancy={v} />}
          <DescriptionCard vacancy={v} onSave={(t) => setField('description_text', t)} onReset={() => resetField('description_text')} />
          <VacancyHistory vacancy={v} fields={fields.data ?? []} />
        </Stack>
      </Box>
      <Box className="vacancy-split-side">
        <Stack gap="md">
          <ApplicationBlock vacancy={v} />
          <InterviewBlock vacancyId={v.id} />
          <NotesEditor key={v.notes} vacancy={v} />
          <CompanyBlock vacancy={v} />
          <GroupBlock
            vacancy={v}
            onUnlink={(memberId, keep) => groupAction(`/vacancies/${memberId}/group?keep_values=${keep}`, 'DELETE')}
            onCanonical={(memberId) => groupAction(`/groups/${v.group_id}/canonical`, 'POST', { other_id: memberId })}
            onConfirm={(memberId) => groupAction(`/vacancies/${memberId}/link/confirm`, 'POST')}
            onReject={(memberId) => groupAction(`/vacancies/${memberId}/link/reject`, 'POST')}
            onConfirmAll={() => groupAction(`/groups/${v.group_id}/confirm`, 'POST')}
          />
          <SimilarBlock vacancy={v} onLink={(otherId) => groupAction(`/vacancies/${id}/links`, 'POST', { other_id: otherId })} />
          <Card withBorder>
            <Group justify="space-between" mb="xs">
              <Title order={5}>Метаданные</Title>
              <UndoButtons vacancyId={id} fields={fields.data ?? []} onApply={apply} />
            </Group>
            {fields.data && (
              <MetadataTable vacancy={v} fields={fields.data} saving={mutate.isPending} onSet={setField} onPatch={patchFields} />
            )}
          </Card>
        </Stack>
      </Box>
    </SplitView>
  )
}
