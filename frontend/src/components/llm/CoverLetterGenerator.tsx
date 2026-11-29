import { Anchor, Badge, Button, Card, Group, Popover, Rating, ScrollArea, SegmentedControl, Select, Stack, Text, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconHistory, IconPlayerStop, IconSparkles } from '@tabler/icons-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { ApiError } from '../../api/client'
import { useGenerations, useLlmConfig } from '../../api/llm'
import type { Generation, LlmCommand, LlmConfig } from '../../api/types'
import { formatDate } from '../../lib/format'
import { commandTitle, effectiveParams, fileProblem, paramsLine, providerModel, STATUS_COLORS, STATUS_LABELS, streamCoverLetter } from '../../lib/llm'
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

/** Above the cover-letter field: the command, language, «Сгенерировать», the command's model and
 * parameters, this vacancy's history (specs 015 §4.2, 055 §7.3). */
export function CoverLetterGenerator(props: Props) {
  const config = useLlmConfig()
  if (!config.data) return null
  const commands = config.data.commands.filter((c) => c.kind === 'cover_letter' && c.enabled)
  if (commands.length === 0) {
    return (
      <Text size="xs" c="dimmed">
        Генерация сопроводительного: нет команд вида «Сопроводительное» — <Anchor component={Link} to="/settings/llm" size="xs">настройки LLM</Anchor>.
      </Text>
    )
  }
  return <Generator {...props} config={config.data} commands={commands} />
}

function Generator({ vacancyId, resume, letter, setLetter, onGeneration, onBusy, config, commands }: Props & { config: LlmConfig; commands: LlmCommand[] }) {
  const [commandId, setCommandId] = useState(() =>
    (config.defaults.cover_letter && commands.some((c) => c.id === config.defaults.cover_letter)
      ? config.defaults.cover_letter
      : commands[0].id),
  )
  const command = commands.find((c) => c.id === commandId) ?? commands[0]
  const provider = config.providers.find((p) => p.id === command.provider)
  const params = effectiveParams(provider, command)
  const model = command.model ?? ''
  const [lang, setLang] = useState<'ru' | 'en'>(() => resume.resumeLang ?? (command.lang !== 'auto' ? command.lang : 'ru'))
  const abort = useRef<AbortController | null>(null)
  const [busy, setBusy] = useState(false)
  const history = useGenerations({ vacancy_id: vacancyId, limit: 30 })

  // The resume's language by default; the user can switch (spec §4.1).
  useEffect(() => {
    if (resume.resumeLang) setLang(resume.resumeLang)
  }, [resume.resumeLang, resume.mode, resume.variantId, resume.snapshotId, resume.fileId])
  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => onBusy?.(busy), [busy, onBusy])

  const problem = (() => {
    if (!command.provider) return 'у команды не задан провайдер'
    if (!config.keys[command.provider]?.set) return 'нет ключа API провайдера'
    if (!model.trim()) return 'не задана модель'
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
    body.append('command_id', command.id)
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

  const items = history.data?.items ?? []
  const pdf = providerModel(provider, model)?.pdf_input ?? provider?.pdf_input ?? false
  return (
    <Stack gap={6}>
      <Group gap="xs" wrap="wrap">
        <Select size="xs" w={230} allowDeselect={false} value={command.id} onChange={(v) => v && setCommandId(v)} disabled={busy}
          data={commands.map((c) => ({ value: c.id, label: commandTitle(c) }))} aria-label="Команда" />
        <SegmentedControl size="xs" value={lang} onChange={(v) => setLang(v as 'ru' | 'en')} disabled={busy}
          data={[{ value: 'ru', label: 'RU' }, { value: 'en', label: 'EN' }]} />
        {busy ? (
          <Button size="xs" color="red" variant="light" leftSection={<IconPlayerStop size={14} />} onClick={() => abort.current?.abort()}>Остановить</Button>
        ) : (
          <Tooltip label={problem} disabled={!problem}>
            <Button size="xs" variant="light" leftSection={<IconSparkles size={14} />} disabled={!!problem} onClick={generate}>Сгенерировать</Button>
          </Tooltip>
        )}
        <HistoryPopover items={items} total={history.data?.total ?? 0} disabled={busy}
          onInsert={(g) => {
            setLetter(g.output)
            onGeneration(g.id)
          }} />
      </Group>
      <Tooltip label={paramsLine(params) || 'параметры провайдера'} multiline maw={420} openDelay={300}>
        <Text size="xs" c="dimmed" lineClamp={1}>
          {command.provider ?? 'провайдер не задан'} · {model || '—'} · {paramsLine(params) || 'параметры провайдера'} · PDF {pdf ? 'файлом' : 'текстом'}
        </Text>
      </Tooltip>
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
    </Stack>
  )
}

function HistoryPopover({ items, total, disabled, onInsert }: {
  items: Generation[]
  total: number
  disabled: boolean
  onInsert: (g: Generation) => void
}) {
  const [opened, setOpened] = useState(false)
  const label = (g: Generation) => g.command_id ?? (g.preset_id ? `${g.preset_id} · старый пресет` : '—')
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
                    <Text size="xs" fw={500}>{label(g)}</Text>
                    <Text size="xs" c="dimmed">{g.model} · {g.lang.toUpperCase()}</Text>
                    <Badge size="xs" variant="light" color={STATUS_COLORS[g.status]}>{STATUS_LABELS[g.status]}</Badge>
                  </Group>
                  {g.rating && <Rating size="xs" value={g.rating} readOnly />}
                </Group>
                <Text size="xs" c="dimmed" lineClamp={1}>{paramsLine(g.params)}</Text>
                <Text size="xs" lineClamp={3} style={{ whiteSpace: 'pre-wrap' }} c={g.error ? 'red' : undefined}>{g.error ?? g.output}</Text>
                <Group gap="xs" mt={4}>
                  <Button size="compact-xs" variant="light" disabled={!g.output} onClick={() => { onInsert(g); setOpened(false) }}>Вставить</Button>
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
