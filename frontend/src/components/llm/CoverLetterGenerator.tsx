import { Alert, Anchor, Badge, Button, Card, Collapse, Group, Modal, Popover, Rating, ScrollArea, SegmentedControl, Select, Stack, Text, TextInput, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconAdjustments, IconHistory, IconPlayerStop, IconSparkles } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { ApiError, api } from '../../api/client'
import { useGenerations, useLlmConfig, useSavePreset } from '../../api/llm'
import type { GenerationDetail, LlmConfig, LlmPreset } from '../../api/types'
import { formatDate } from '../../lib/format'
import { draftOf, fileProblem, paramsLine, type PresetDraft, presetTitle, sameDraft, STATUS_COLORS, STATUS_LABELS, streamCoverLetter } from '../../lib/llm'
import { PresetFields } from './PresetFields'
import { MemoryHint } from '../memory/MemoryHint'

export interface ResumeChoice {
  /** The chosen resume: a variant, a TeX document, a library snapshot, an uploaded file or a library file (spec 034). */
  mode: 'variant' | 'document' | 'snapshot' | 'file'
  variantId: string | null
  variantErrors: boolean
  /** A TeX document: its PDF goes like a PDF file (spec 020 §5.2). */
  documentId?: string | null
  documentBroken?: boolean
  /** A library snapshot: its stored resume goes to the model (spec 034 §2). */
  snapshotId?: string | null
  /** The letter's default language: the resume's own, when it has one (spec 015 §4.1). */
  resumeLang: 'ru' | 'en' | null
  /** A new upload; when a library file is chosen, `fileId` is set instead (spec 034 §3). */
  file: File | null
  fileId?: string | null
  /** Why the chosen resume cannot be sent to the model (a snapshot without `resolved`, or a
   * library file that is not TXT/MD). */
  unsupported?: string | null
}

interface Props {
  vacancyId: number
  resume: ResumeChoice
  letter: string
  setLetter: (text: string | ((prev: string) => string)) => void
  /** The generation the letter came from; null once it is replaced by another source. */
  onGeneration: (id: number | null) => void
  onBusy?: (busy: boolean) => void
}

/** Above the cover-letter field: preset, language, «Сгенерировать», one-off parameters,
 * this vacancy's history (spec 015 §4.2). */
export function CoverLetterGenerator(props: Props) {
  const config = useLlmConfig()
  if (!config.data) return null
  if (config.data.presets.length === 0) {
    return (
      <Text size="xs" c="dimmed">
        Генерация сопроводительного: нет пресетов — <Anchor component={Link} to="/settings/llm" size="xs">настройки LLM</Anchor>.
      </Text>
    )
  }
  return <Generator {...props} config={config.data} />
}

const OUTCOME_FIELDS = ['model', 'stream', 'messages', 'system']

function Generator({ vacancyId, resume, letter, setLetter, onGeneration, onBusy, config }: Props & { config: LlmConfig }) {
  const [presetId, setPresetId] = useState(() => config.default_preset ?? config.presets[0].id)
  const preset = config.presets.find((p) => p.id === presetId) ?? config.presets[0]
  const [draft, setDraft] = useState<PresetDraft>(() => draftOf(preset))
  const [lang, setLang] = useState<'ru' | 'en'>(resume.resumeLang ?? 'ru')
  const [showParams, setShowParams] = useState(false)
  const [naming, setNaming] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const [busy, setBusy] = useState(false)
  const history = useGenerations({ vacancy_id: vacancyId, limit: 30 })
  const savePreset = useSavePreset()

  // The resume's language by default; the user can switch (spec §4.1).
  useEffect(() => {
    if (resume.resumeLang) setLang(resume.resumeLang)
  }, [resume.resumeLang, resume.mode, resume.variantId, resume.snapshotId, resume.fileId])
  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => onBusy?.(busy), [busy, onBusy])

  const changed = !sameDraft(draft, draftOf(preset))
  const choosePreset = (id: string) => {
    const next = config.presets.find((p) => p.id === id)
    if (!next) return
    setPresetId(id)
    setDraft(draftOf(next))
  }

  const problem = (() => {
    if (!config.keys[draft.provider]?.set) return 'нет ключа API провайдера'
    if (!draft.model.trim()) return 'не задана модель'
    if (resume.unsupported) return resume.unsupported
    if (resume.mode === 'variant') {
      if (!resume.variantId) return 'выберите вариант резюме'
      if (resume.variantErrors) return 'в варианте резюме есть ошибки'
    } else if (resume.mode === 'document') {
      if (!resume.documentId) return 'выберите TeX-документ'
      if (resume.documentBroken) return 'TeX-документ не собирается'
    } else if (resume.mode === 'snapshot') {
      if (!resume.snapshotId) return 'выберите снимок резюме'
    } else if (resume.fileId) {
      // a library file: its format is checked in `unsupported` above
    } else {
      if (!resume.file) return 'выберите файл резюме'
      return fileProblem(resume.file)
    }
    return null
  })()

  const run = async () => {
    const previous = letter
    const body = new FormData()
    body.append('lang', lang)
    body.append('preset_id', preset.id)
    if (changed) body.append('overrides', JSON.stringify(draft))
    if (resume.mode === 'variant') body.append('cv_variant_id', resume.variantId!)
    else if (resume.mode === 'document') body.append('cv_document_id', resume.documentId!)
    else if (resume.mode === 'snapshot') body.append('cv_snapshot_id', resume.snapshotId!)
    else if (resume.fileId) body.append('cv_file_id', resume.fileId)
    else body.append('resume', resume.file!)
    const controller = new AbortController()
    abort.current = controller
    setBusy(true)
    setLetter('')
    onGeneration(null)
    let failed = false
    try {
      await streamCoverLetter(vacancyId, body, (e) => {
        if ('generation_id' in e) onGeneration(e.generation_id)
        else if ('delta' in e) setLetter((t) => t + e.delta)
        else if ('error' in e) {
          failed = true
          notifications.show({ color: 'red', title: 'Ошибка провайдера', message: e.error, autoClose: 12000 })
        }
      }, controller.signal)
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        failed = true
        const e = err as ApiError
        notifications.show({ color: 'red', title: 'Не удалось сгенерировать', message: [e.message, ...(e.errors ?? [])].join('\n'), autoClose: 10000 })
      }
    } finally {
      abort.current = null
      setBusy(false)
      history.refetch()
      // A stopped stream is saved by the server a moment after the client goes away.
      window.setTimeout(() => history.refetch(), 1500)
    }
    if (failed) {
      setLetter(previous) // spec §4.2 p.6
      onGeneration(null)
    }
  }

  const generate = () => {
    if (!letter.trim()) return void run()
    modals.openConfirmModal({
      title: 'Заменить текущий текст?',
      children: <Text size="sm">Текст в поле сопроводительного заменится новым черновиком.</Text>,
      labels: { confirm: 'Заменить', cancel: 'Отмена' },
      onConfirm: () => void run(),
    })
  }

  const update = () =>
    modals.openConfirmModal({
      title: `Обновить пресет «${presetTitle(preset)}»?`,
      children: <Text size="sm">Пресет в llm.yaml перезапишется текущими параметрами.</Text>,
      labels: { confirm: 'Обновить', cancel: 'Отмена' },
      onConfirm: () =>
        savePreset.mutate(
          { preset: { ...preset, ...draft }, create: false },
          { onSuccess: () => notifications.show({ message: `Пресет «${presetTitle(preset)}» обновлён` }) },
        ),
    })

  const loadFrom = async (id: number) => {
    const g = await api<GenerationDetail>(`/llm/generations/${id}`)
    const params = Object.fromEntries(Object.entries(g.params).filter(([k]) => !OUTCOME_FIELDS.includes(k)))
    if (g.preset_id && config.presets.some((p) => p.id === g.preset_id)) setPresetId(g.preset_id)
    setDraft({
      provider: g.provider_id,
      model: g.model,
      params,
      prompt: g.prompt_id,
      pdf_input: draft.pdf_input,
    })
    setLang(g.lang)
    setShowParams(true)
  }

  const items = history.data?.items ?? []
  return (
    <Stack gap={6}>
      <Group gap="xs" wrap="wrap">
        <Select size="xs" w={220} allowDeselect={false} value={preset.id} onChange={(v) => v && choosePreset(v)} disabled={busy}
          data={config.presets.map((p) => ({ value: p.id, label: presetTitle(p) }))} aria-label="Пресет" />
        <SegmentedControl size="xs" value={lang} onChange={(v) => setLang(v as 'ru' | 'en')} disabled={busy}
          data={[{ value: 'ru', label: 'RU' }, { value: 'en', label: 'EN' }]} />
        {busy ? (
          <Button size="xs" color="red" variant="light" leftSection={<IconPlayerStop size={14} />} onClick={() => abort.current?.abort()}>Остановить</Button>
        ) : (
          <Tooltip label={problem} disabled={!problem}>
            <Button size="xs" variant="light" leftSection={<IconSparkles size={14} />} disabled={!!problem} onClick={generate}>Сгенерировать</Button>
          </Tooltip>
        )}
        <Button size="xs" variant={showParams ? 'light' : 'subtle'} color="gray" leftSection={<IconAdjustments size={14} />} onClick={() => setShowParams((s) => !s)}>
          Параметры{changed ? ' · изменено' : ''}
        </Button>
        <HistoryPopover items={items} total={history.data?.total ?? 0} disabled={busy}
          onInsert={(g) => {
            setLetter(g.output)
            onGeneration(g.id)
          }}
          onLoad={(id) => void loadFrom(id)} />
      </Group>
      <MemoryHint usage="cover_letter" />
      {problem === 'нет ключа API провайдера' && (
        <Text size="xs" c="dimmed">
          Ключ задаётся в <Anchor component={Link} to="/settings/llm" size="xs">настройках LLM</Anchor>.
        </Text>
      )}
      {resume.mode === 'file' && !resume.unsupported && (resume.fileId || (resume.file && !fileProblem(resume.file))) && (
        <Text size="xs" c="orange">Файл уходит в LLM целиком, вместе с контактами.</Text>
      )}
      {resume.mode === 'document' && resume.documentId && !resume.documentBroken && (
        <Text size="xs" c="orange">PDF TeX-документа уходит в LLM целиком, вместе с контактами.</Text>
      )}
      <Collapse expanded={showParams}>
        <Card withBorder p="sm">
          <PresetFields config={config} value={draft} onChange={setDraft} />
          <Group mt="sm" gap="xs">
            <Button size="xs" variant="light" disabled={!changed} loading={savePreset.isPending} onClick={() => setNaming(true)}>Сохранить как новый пресет</Button>
            <Button size="xs" variant="subtle" disabled={!changed} onClick={update}>Обновить «{presetTitle(preset)}»</Button>
            <Button size="xs" variant="subtle" color="gray" disabled={!changed} onClick={() => setDraft(draftOf(preset))}>Сбросить</Button>
            <Text size="xs" c="dimmed">Изменения действуют только на эту генерацию, пока не сохранены.</Text>
          </Group>
          {savePreset.error && <Alert mt="xs" color="red">{(savePreset.error as ApiError).message} {(savePreset.error as ApiError).errors?.join('; ')}</Alert>}
        </Card>
      </Collapse>
      <NewPresetModal opened={naming} onClose={() => setNaming(false)} existing={config.presets} base={preset}
        onSave={(id, name) =>
          savePreset.mutate(
            { preset: { id, name, ...draft }, create: true },
            {
              onSuccess: () => {
                setNaming(false)
                setPresetId(id)
                notifications.show({ message: `Пресет «${name || id}» сохранён в llm.yaml` })
              },
            },
          )
        } saving={savePreset.isPending} />
    </Stack>
  )
}

const slug = (text: string) =>
  text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')

function NewPresetModal({ opened, onClose, existing, base, onSave, saving }: {
  opened: boolean
  onClose: () => void
  existing: LlmPreset[]
  base: LlmPreset
  onSave: (id: string, name: string) => void
  saving: boolean
}) {
  const [name, setName] = useState('')
  const [id, setId] = useState('')
  useEffect(() => {
    if (opened) {
      setName(`${presetTitle(base)} (копия)`)
      setId('')
    }
  }, [opened, base])
  let auto = slug(name) || `${base.id}-2`
  if (/^[^a-z0-9]/.test(auto)) auto = `p-${auto}`
  const finalId = id.trim() || auto
  const taken = existing.some((p) => p.id === finalId)
  return (
    <Modal opened={opened} onClose={onClose} title="Новый пресет" size="sm">
      <Stack gap="sm">
        <TextInput label="Название" value={name} onChange={(e) => setName(e.currentTarget.value)} data-autofocus />
        <TextInput label="id" description="латиница, цифры, «-», «_», «.»; не меняется" placeholder={auto} value={id} onChange={(e) => setId(e.currentTarget.value)}
          error={taken ? 'такой id уже есть' : undefined} />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={onClose}>Отмена</Button>
          <Button loading={saving} disabled={taken} onClick={() => onSave(finalId, name.trim())}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}

function HistoryPopover({ items, total, disabled, onInsert, onLoad }: {
  items: { id: number; created_at: string; preset_id: string | null; model: string; params: Record<string, unknown>; lang: string; output: string; status: keyof typeof STATUS_LABELS; rating: number | null; error: string | null }[]
  total: number
  disabled: boolean
  onInsert: (g: { id: number; output: string }) => void
  onLoad: (id: number) => void
}) {
  const [opened, setOpened] = useState(false)
  return (
    <Popover opened={opened} onChange={setOpened} width={560} position="bottom-end" shadow="md" withArrow>
      <Popover.Target>
        <Button size="xs" variant="subtle" color="gray" leftSection={<IconHistory size={14} />} disabled={disabled || total === 0} onClick={() => setOpened((o) => !o)}>
          История ({total})
        </Button>
      </Popover.Target>
      {/* The modal's background, not Mantine's white: the history cards stand out (spec 001 §8.0). */}
      <Popover.Dropdown p="xs" bg="var(--mantine-color-body)">
        <ScrollArea.Autosize mah={420}>
          <Stack gap="xs">
            {items.map((g) => (
              <Card key={g.id} withBorder p="xs">
                <Group justify="space-between" gap="xs" wrap="nowrap">
                  <Group gap={6} wrap="nowrap">
                    <Text size="xs" c="dimmed">{formatDate(g.created_at)}</Text>
                    <Text size="xs" fw={500}>{g.preset_id ?? '—'}</Text>
                    <Text size="xs" c="dimmed">{g.model} · {g.lang.toUpperCase()}</Text>
                    <Badge size="xs" variant="light" color={STATUS_COLORS[g.status]}>{STATUS_LABELS[g.status]}</Badge>
                  </Group>
                  {g.rating && <Rating size="xs" value={g.rating} readOnly />}
                </Group>
                <Text size="xs" c="dimmed" lineClamp={1}>{paramsLine(g.params)}</Text>
                <Text size="xs" lineClamp={3} style={{ whiteSpace: 'pre-wrap' }} c={g.error ? 'red' : undefined}>{g.error ?? g.output}</Text>
                <Group gap="xs" mt={4}>
                  <Button size="compact-xs" variant="light" disabled={!g.output} onClick={() => { onInsert(g); setOpened(false) }}>Вставить</Button>
                  <Button size="compact-xs" variant="subtle" onClick={() => { onLoad(g.id); setOpened(false) }}>Взять параметры</Button>
                </Group>
              </Card>
            ))}
            {total > items.length && (
              <Anchor component={Link} to="/generations" size="xs">Все генерации ({total})</Anchor>
            )}
          </Stack>
        </ScrollArea.Autosize>
      </Popover.Dropdown>
    </Popover>
  )
}
