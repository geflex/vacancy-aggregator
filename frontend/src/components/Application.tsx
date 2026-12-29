import { matchingNames, ranked } from '../lib/cvPurpose'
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
import { IconFileText, IconFileTypography, IconNote, IconPlus, IconSend } from '@tabler/icons-react'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { useSettings, useSpecializations, useApplicationMutation, useCvDocuments, useCvFiles, useCvMatches, useCvSnapshots, useCvVariants, useExternalCvs, usePlatformLabels, useVacancy } from '../api/hooks'
import { chatKeys, useDeleteDraft, useDraft, useSaveDraft } from '../api/chat'
import { ApiError } from '../api/client'
import type { ApplicationEvent, SkillMatch, VacancyDetail, VacancyItem } from '../api/types'
import { OUTCOME_COLORS, STAGE_COLORS, priorityColor, useLabels } from '../lib/applications'
import { formatDate } from '../lib/format'
import { CreateDocumentModal, type DocumentSource } from './cv/CreateDocumentModal'
import { CreateVariantModal } from './cv/CreateVariantModal'
import { CoverLetterGenerator } from './llm/CoverLetterGenerator'
import { CompanyWarning } from './Company'
import { SubmitButton } from './SubmitButton'
import { matchHint } from '../lib/match'
import { libraryFileProblem } from '../lib/llm'
import { MatchBadge } from './MatchBadge'
import { buildGenericCvId, CvSelect } from './cv/CvSelect'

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
export function NotesPopover({ notes, label = 'Заметки', className }: { notes: string; label?: string; className?: string }) {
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
        <Tooltip label={label} disabled={opened}>
          <ActionIcon size="sm" variant="subtle" color="yellow" className={className} onClick={() => setOpened((o) => !o)}>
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

/** The resume is a variant or a TeX document (a snapshot of it goes to the library), an existing
 * snapshot, a new file or a library file (spec 016 §8, 020 §6). */
export function ApplyModal({ vacancyId, opened, onClose, onDone, variantId }: ApplyProps) {
  const variants = (useCvVariants().data ?? []).map(
    (v) => ({genericId: buildGenericCvId({kind: "variant", id: v.id}), ...v})
  )
  const snapshots = (useCvSnapshots(opened).data ?? []).map(
    (s) => ({genericId: buildGenericCvId({kind: "snapshot", id: s.id}), ...s})
  )
  const files = useCvFiles(opened).data ?? []
  const documentsQuery = useCvDocuments(opened)
  const documents = (documentsQuery.data ?? []).map(
    (d) => ({genericId: buildGenericCvId({kind: "document", id: d.id}), ...d})
  )
  const matchesQuery = useCvMatches(vacancyId, opened)
  const vacancy = useVacancy(vacancyId).data // for the warning about the company (spec 021 §4.3)
  const labels = usePlatformLabels()
  const externalCvs = useExternalCvs({platform: vacancy?.platform, enabled: Boolean(vacancy)}).data ?? []
  const matches = matchesQuery.data
  const matchOf = new Map<string, SkillMatch | null>([
    ...(matches?.variants.map((m) => [buildGenericCvId({kind: "variant", id: m.variant_id}), m.match] as const) ?? []),
    ...(matches?.documents.map((m) => [buildGenericCvId({kind: "document", id: m.document_id}), m.match] as const) ?? []),
    ...(matches?.snapshots.map((m) => [buildGenericCvId({kind: "snapshot", id: m.snapshot_id}), m.match] as const) ?? []),
  ])
  // A document edited in another tab («Поправить TeX…»): the list follows on return (spec 020 §6).
  const { refetch: refetchDocuments } = documentsQuery
  const { refetch: refetchMatches } = matchesQuery
  useEffect(() => {
    if (!opened) return
    const refresh = () => {
      refetchDocuments()
      refetchMatches()
    }
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [opened, refetchDocuments, refetchMatches])
  const skillsFirst = useSettings(opened).data?.effective?.ranking?.cv_order === 'skills_first'
  const registry = useSpecializations(opened).data?.specializations ?? []
  const wanted = matchingNames(vacancy?.metadata?.specialization, registry.map(s => s.name))
  const purposes = new Map([...variants, ...documents, ...snapshots].map(item => [item.genericId, item] as const))
  const publication = (ext: { snapshot_id: number | null }) => purposes.get(`s:${ext.snapshot_id}`)
  const score = (item: { genericId: string }) => matchOf.get(item.genericId)?.score ?? -1
  const sortLocal = <T extends (typeof variants | typeof documents | typeof snapshots)[number]>(items: T[]) =>
    ranked(items, item => item, wanted, score, skillsFirst)
  const sortedVariants = sortLocal(variants)
  const sortedSnapshots = sortLocal(snapshots)
  const sortedDocuments = sortLocal(documents)
  const sortedExternal = ranked(externalCvs, publication, wanted)
  const sortedFiles = ranked(files, file => file, wanted)
  const filesById = new Map(files.map(file => [`f:${file.id}`, file]))

  const hasCv = variants.length > 0 || snapshots.length > 0 || documents.length > 0
  // Keep the previous preselection among documents bound to this vacancy (spec 020 §6).
  const boundDocument = documents.filter(d => d.vacancy?.id === vacancyId)
    .sort((a, b) => score(b) - score(a))[0]
  const [tex, setTex] = useState<DocumentSource | null>(null)
  const [source, setSource] = useState<'variant' | 'file'>('variant')
  const [fileMode, setFileMode] = useState<'new' | 'library'>('new')
  const [choice, setChoice] = useState<string | null>(null)
  const [libraryFile, setLibraryFile] = useState<string | null>(null)
  const [resume, setResume] = useState<File | null>(null)
  const [letter, setLetter] = useState('')
  const [generationId, setGenerationId] = useState<number | null>(null)
  const [generating, setGenerating] = useState(false)
  const mutate = useApplicationMutation()
  const queryClient = useQueryClient()
  // The draft lives in the database (spec 046 §6.1): restored on open, saved while typing.
  const draft = useDraft(vacancyId, opened)
  const saveDraft = useSaveDraft(vacancyId)
  const deleteDraft = useDeleteDraft(vacancyId)
  const [draftState, setDraftState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle')
  const savedText = useRef<string>('')
  const loadedOpen = useRef(false)
  const letterRef = useRef(letter)
  letterRef.current = letter
  const wasGenerating = useRef(false)
  useEffect(() => {
    if (!opened) {
      loadedOpen.current = false
      wasGenerating.current = false
      setDraftState('idle')
      return
    }
    if (loadedOpen.current || draft.data === undefined) return
    loadedOpen.current = true
    const saved = draft.data
    savedText.current = saved?.text ?? ''
    if (saved?.text) {
      setLetter(saved.text)
      setGenerationId(saved.generation_id)
      setDraftState('saved')
      if (saved.cv_variant_id !== null && choice === null) setChoice(`v:${saved.cv_variant_id}`)
    }
  }, [opened, draft.data, choice, setLetter])
  const chosen = choice ?? (boundDocument ? `d:${boundDocument.id}` : variantId ? `v:${variantId}` : null)
  const flush = async () => {
    const text = letterRef.current
    if (!opened || generating || text === savedText.current) return
    setDraftState('saving')
    try {
      await saveDraft.mutateAsync({
        text,
        lang: draft.data?.lang ?? 'ru',
        cv_variant_id: chosen?.startsWith('v:') ? Number(chosen.slice(2)) : (draft.data?.cv_variant_id ?? null),
        source: 'manual',
      })
      savedText.current = text
      setDraftState(text.trim() ? 'saved' : 'idle')
    } catch {
      setDraftState('error')
    }
  }
  useEffect(() => {
    if (!opened || generating || !loadedOpen.current || letter === savedText.current) return
    setDraftState('saving')
    const timer = window.setTimeout(() => void flush(), 700)
    return () => window.clearTimeout(timer)
  }, [letter, opened, generating, draft.data?.lang, chosen])
  useEffect(() => {
    if (wasGenerating.current && !generating) {
      // The server writes the finished letter into the draft (spec 046 §3.2).
      savedText.current = letterRef.current
      setDraftState(letterRef.current.trim() ? 'saved' : 'idle')
      void draft.refetch()
    }
    wasGenerating.current = generating
  }, [generating, draft])
  const clearDraft = () =>
    modals.openConfirmModal({
      title: 'Очистить черновик?',
      children: <Text size="sm">Текст черновика удалится. Сопроводительное уже отправленного отклика это не затронет.</Text>,
      labels: { confirm: 'Очистить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => {
        setLetter('')
        savedText.current = ''
        setDraftState('idle')
        setGenerationId(null)
        deleteDraft.mutate()
      },
    })
  const useCv = source === 'variant' && hasCv
  const externalSnapshots = new Map(externalCvs.map((cv) => [`ext:${cv.id}`, cv.snapshot_id]))
  const getActualValue = (value: string | null) => {
    if (!value?.startsWith('ext:')) return value
    const snapshotId = externalSnapshots.get(value)
    return snapshotId == null ? null : `s:${snapshotId}`
  }
  const actualChosen = getActualValue(chosen)
  const chosenVariant = actualChosen?.startsWith('v:') ? sortedVariants.find((v) => v.genericId === actualChosen) : undefined
  const chosenSnapshot = actualChosen?.startsWith('s:') ? snapshots.find((s) => s.genericId === actualChosen) : undefined
  const chosenDocument = actualChosen?.startsWith('d:') ? documents.find((d) => d.genericId === actualChosen) : undefined
  const chosenFile = libraryFile ? files.find((f) => String(f.id) === libraryFile) : undefined
  const texSource: DocumentSource | null = chosenVariant && !chosenVariant.errors
    ? { origin: 'variant', id: chosenVariant.id, name: chosenVariant.name }
    : chosenSnapshot?.source_name?.endsWith('.tex')
      ? { origin: 'snapshot', id: chosenSnapshot.id, name: chosenSnapshot.name }
      : null
  const chosenMatch = actualChosen ? (matchOf.get(actualChosen) ?? null) : null
  const fromLibrary = !useCv && fileMode === 'library' && files.length > 0
  const ready = useCv ? !!(chosenVariant || chosenSnapshot || (chosenDocument && chosenDocument.build_ok !== false)) : fromLibrary ? !!libraryFile : !!resume
  const submit = (allowSingle = false) => {
    void flush()
    const body = new FormData()
    if (useCv && chosenVariant) body.append('cv_variant_id', String(chosenVariant.id))
    else if (useCv && chosenSnapshot) body.append('cv_snapshot_id', String(chosenSnapshot.id))
    else if (useCv && chosenDocument) body.append('cv_document_id', String(chosenDocument.id))
    else if (fromLibrary) body.append('cv_file_id', libraryFile!)
    else body.append('resume', resume!)
    body.append('cover_letter', letter)
    if (generationId !== null && letter.trim()) body.append('generation_id', String(generationId))
    if (allowSingle) body.append('allow_single_language', 'true')
    mutate.mutate({ path: `/vacancies/${vacancyId}/application`, method: 'POST', body }, {
      onSuccess: () => {
        setResume(null)
        setChoice(null)
        setLibraryFile(null)
        setLetter('')
        setGenerationId(null)
        savedText.current = ''
        queryClient.invalidateQueries({ queryKey: chatKeys.drafts(vacancyId) })
        onDone?.()
        onClose()
      },
      // The snapshot's second language did not build: ask before making a one-language one (033).
      onError: (error) => {
        if (allowSingle || !(error instanceof ApiError) || error.code !== 'alt-unavailable') return
        modals.openConfirmModal({
          title: 'Вторая версия резюме не собралась',
          children: <Text size="sm">{error.message}</Text>,
          labels: { confirm: 'Откликнуться с основным', cancel: 'Отмена' },
          onConfirm: () => submit(true),
        })
      },
    })
  }
  const option = (key: string, label: string, disabled = false) => ({ value: key, label, disabled })
  const close = () => {
    void flush()
    onClose()
  }
  return (
    <Modal opened={opened} onClose={close} title="Отклик" size="lg">
      <Stack gap="sm">
        {vacancy && <CompanyWarning vacancy={vacancy} />}
        {hasCv && (
          <SegmentedControl size="xs" value={source} onChange={(v) => setSource(v as 'variant' | 'file')}
            data={[{ value: 'variant', label: 'Вариант резюме' }, { value: 'file', label: 'Файл' }]} />
        )}
        {useCv ? (
          <Group gap="xs" align="flex-end">
          <CvSelect
            label="Резюме" 
            required
            value={chosen} 
            onChange={setChoice} 
            style={{ flex: '1 1 280px', minWidth: 0 }}
            description={chosenSnapshot
              ? 'Снимок отправится как есть — таким, каким он сохранён в библиотеке'
              : chosenDocument
                ? 'К отклику сохранится снимок TeX-документа — дальнейшие правки документа его не изменят'
                : 'К отклику сохранится снимок варианта (в библиотеке резюме) — дальнейшие правки варианта его не изменят'}
            data={[
              ...(externalCvs.length && vacancy
                ? [{
                    group: `Внешние резюме ${labels[vacancy.platform] ?? vacancy.platform}`,
                    items: sortedExternal.map((ext) => option(`ext:${ext.id}`, ext.name, !ext.snapshot_id)),
                  }]
                : []),
              {
                group: 'Варианты',
                items: sortedVariants.map(
                  (v) => option(
                    buildGenericCvId({kind: "variant", id: v.id}), 
                    `${v.name} (${v.lang.toUpperCase()})${v.errors ? ' — есть ошибки' : ''}`, 
                    v.errors > 0
                  )
                ),
              },
              ...(sortedDocuments.length
                ? [{
                    group: 'TeX-документы',
                    items: sortedDocuments.map((d) =>
                      option(
                        `d:${d.id}`, 
                        `${d.name}${d.lang ? ` (${d.lang.toUpperCase()})` : ''}${d.build_ok === false ? ' — не собирается' : ''}`, 
                        d.build_ok === false)),
                  }]
                : []),
              ...(sortedSnapshots.length
                ? [{
                    group: 'Снимки',
                    items: sortedSnapshots.map((s) =>
                      option(
                        `s:${s.id}`, 
                        `${s.name}${s.lang ? ` (${s.lang.toUpperCase()})` : ''} — ${formatDate(s.created_at)}`
                      )),
                  }]
                : []),
            ]}
            optionName={id => purposes.get(id)?.name}
            purposeOf={id => purposes.get(getActualValue(id) ?? '')}
            wanted={wanted}
            renderRightOptionSection={(o) => (<MatchBadge match={matchOf.get(getActualValue(o.value) ?? '') ?? null} tooltip={false} compact />)}
            />
          <Tooltip label={texSource ? 'Создать TeX-документ под эту вакансию и открыть его в новой вкладке' : 'Выберите вариант без ошибок или снимок с исходником LaTeX'}>
            <Button variant="light" color="violet" leftSection={<IconFileTypography size={16} />} disabled={!texSource}
              onClick={() => setTex(texSource)}>Поправить TeX…</Button>
          </Tooltip>
          </Group>
        ) : (
          <Stack gap={6}>
            {files.length > 0 && (
              <SegmentedControl size="xs" value={fileMode} onChange={(v) => setFileMode(v as 'new' | 'library')} style={{ alignSelf: 'flex-start' }}
                data={[{ value: 'new', label: 'Загрузить новый' }, { value: 'library', label: 'Из библиотеки' }]} />
            )}
            {fromLibrary ? (
              <CvSelect label="Резюме" required value={libraryFile ? `f:${libraryFile}` : null}
                onChange={id => setLibraryFile(id.slice(2))} wanted={wanted}
                optionName={id => filesById.get(id)?.name}
                purposeOf={id => filesById.get(id)}
                data={sortedFiles.map(f => ({
                  value: `f:${f.id}`,
                  label: `${f.name}${f.lang ? ` (${f.lang.toUpperCase()})` : ''} — ${f.filename}, ${formatDate(f.created_at)}`,
                }))} />
            ) : (
              <FileInput label="Резюме" required clearable placeholder="PDF, DOC, DOCX, ODT, RTF, TXT, MD — до 10 МБ; TEX — до 1 МБ"
                description={resume?.name.toLowerCase().endsWith('.tex')
                  ? 'Станет TeX-документом под эту вакансию; к отклику сохранится его снимок с PDF'
                  : 'Файл попадёт в библиотеку резюме'}
                accept=".pdf,.doc,.docx,.odt,.rtf,.txt,.md,.tex" leftSection={<IconFileText size={16} />} value={resume} onChange={setResume} />
            )}
          </Stack>
        )}
        {useCv && (chosenMatch || matches?.profile) && (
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
          <Group justify="space-between" align="center">
            <Text size="sm" fw={500}>Сопроводительное</Text>
            <Group gap="xs">
              {draftState === 'saving' && <Text size="xs" c="dimmed">Сохраняется…</Text>}
              {draftState === 'saved' && <Text size="xs" c="green">Сохранено</Text>}
              {draftState === 'error' && (
                <Group gap={4}>
                  <Text size="xs" c="red">Не сохранено</Text>
                  <Button size="compact-xs" variant="subtle" onClick={() => void flush()}>Повторить</Button>
                </Group>
              )}
              {letter.trim() && (
                <Button size="compact-xs" variant="subtle" color="gray" disabled={generating} onClick={clearDraft}>
                  Очистить черновик
                </Button>
              )}
            </Group>
          </Group>
          {opened && (
            <CoverLetterGenerator vacancyId={vacancyId} letter={letter} setLetter={setLetter} onGeneration={setGenerationId} onBusy={setGenerating}
              resume={{
                mode: useCv ? (chosenDocument ? 'document' : chosenSnapshot ? 'snapshot' : 'variant') : 'file',
                variantId: chosenVariant ? String(chosenVariant.id) : null,
                variantErrors: !!chosenVariant && chosenVariant.errors > 0,
                documentId: chosenDocument ? String(chosenDocument.id) : null,
                documentBroken: chosenDocument?.build_ok === false,
                snapshotId: chosenSnapshot ? String(chosenSnapshot.id) : null,
                resumeLang: (chosenVariant?.lang ?? chosenSnapshot?.lang ?? chosenDocument?.lang ?? chosenFile?.lang ?? null) as 'ru' | 'en' | null,
                file: useCv || fromLibrary ? null : resume,
                fileId: fromLibrary ? libraryFile : null,
                unsupported: chosenSnapshot && useCv && !chosenSnapshot.has_resolved
                  ? 'у снимка нет итогового резюме для генерации — выберите вариант или файл'
                  : fromLibrary && chosenFile
                    ? libraryFileProblem(chosenFile.filename)
                    : null,
              }} />
          )}
          <Textarea aria-label="Сопроводительное" autosize minRows={6} resize="vertical" value={letter} readOnly={generating}
            onChange={(e) => setLetter(e.currentTarget.value)} />
        </Stack>
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton disabled={!ready || generating} loading={mutate.isPending} onClick={() => submit()}>Откликнуться</SubmitButton>
        </Group>
      </Stack>
      <CreateDocumentModal opened={tex !== null} source={tex} newTab onClose={() => setTex(null)}
        vacancy={tex ? { id: vacancyId, platform: vacancy?.platform, name: `${tex.name} (TeX)` } : undefined}
        onCreated={(made) => setChoice(`d:${made.id}`)} />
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
  const [params, setParams] = useSearchParams()
  const draft = useDraft(vacancy.id)
  const app = vacancy.application
  const hasDraft = !!draft.data?.text.trim()
  // `?apply=1` from the chat opens the dialog straight with the draft (spec 046 §6.1).
  useEffect(() => {
    if (!app && params.get('apply') === '1') setApplying(true)
  }, [app, params])
  useEffect(() => {
    if (applying || params.get('apply') !== '1') return
    const next = new URLSearchParams(params)
    next.delete('apply')
    setParams(next, { replace: true })
  }, [applying, params, setParams])
  const company = vacancy.company ?? (typeof vacancy.metadata.company === 'string' ? vacancy.metadata.company : null)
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
          <Button size="xs" leftSection={<IconSend size={14} />} onClick={() => setApplying(true)}>
            {hasDraft ? 'Продолжить черновик' : 'Откликнуться'}
          </Button>
        )}
      </Group>
      {!app && hasDraft && draft.data && (
        <Text size="xs" c="dimmed" mb="xs">черновик · сохранён {formatDate(draft.data.updated_at)}</Text>
      )}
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
            {app.cv_snapshot ? (
              <Text size="xs" c="dimmed">
                снимок <Anchor component={Link} to={`/cv/snapshots/${app.cv_snapshot.id}`} size="xs">{app.cv_snapshot.name}</Anchor>
                {app.cv_variant && (
                  <> варианта <Anchor component={Link} to={`/cv/${app.cv_variant.id}`} size="xs">{app.cv_variant.name}</Anchor></>
                )}
                {app.cv_document && (
                  <> TeX-документа <Anchor component={Link} to={`/cv/documents/${app.cv_document.id}`} size="xs">{app.cv_document.name}</Anchor></>
                )}
              </Text>
            ) : app.cv_variant ? (
              <Text size="xs" c="dimmed">
                снимок варианта <Anchor component={Link} to={`/cv/${app.cv_variant.id}`} size="xs">{app.cv_variant.name}</Anchor>
              </Text>
            ) : null}
            {app.cv_file && (
              <Text size="xs" c="dimmed">
                файл <Anchor component={Link} to={`/cv/files/${app.cv_file.id}`} size="xs">{app.cv_file.name}</Anchor> в библиотеке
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
        vacancy={{ id: vacancy.id, platform: vacancy.platform, name: company ? `${company} — ${vacancy.title}` : vacancy.title }} />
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
