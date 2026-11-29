import {
  Alert,
  Autocomplete,
  Button,
  Divider,
  Group,
  Modal,
  MultiSelect,
  NumberInput,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
} from '@mantine/core'
import { useEffect, useState } from 'react'

import type {
  CommandKind,
  ContextBlock,
  FeedReviewSettings,
  LetterLang,
  LlmCommand,
  LlmConfig,
  LlmStep,
  PromptOut,
} from '../../api/types'
import { PLATFORM_LABELS } from '../../lib/format'
import { effectiveParams, modelWarning, paramsLine } from '../../lib/llm'
import { useDiscardGuard } from '../../lib/unsaved'
import { ParamsEditor } from './ParamsEditor'

const KINDS: { value: CommandKind; label: string }[] = [
  { value: 'prompt', label: 'Промпт' },
  { value: 'cover_letter', label: 'Сопроводительное' },
  { value: 'tailor', label: 'Адаптация резюме' },
  { value: 'interview', label: 'Подготовка к собеседованию' },
  { value: 'analyst', label: 'Аналитик' },
  { value: 'metadata', label: 'Дозаполнение метаданных' },
  { value: 'feed_review', label: 'Разбор ленты' },
]

const STEPS: Record<'tailor' | 'interview' | 'analyst' | 'metadata' | 'feed_review', string[]> = {
  tailor: ['suggest'],
  interview: ['ask', 'grade', 'dont_know'],
  analyst: ['generate_sql', 'answer'],
  metadata: ['fill'],
  feed_review: ['triage', 'decide'],
}

const STEP_LABELS: Record<string, string> = {
  suggest: 'Предложения (suggest)',
  ask: 'Вопрос (ask)',
  grade: 'Оценка (grade)',
  dont_know: 'Не знаю (dont_know)',
  generate_sql: 'Запрос (generate_sql)',
  answer: 'Ответ (answer)',
  fill: 'Дозаполнение (fill)',
  triage: 'Триаж (triage)',
  decide: 'Решение (decide)',
}

const CONTEXTS: { value: ContextBlock; label: string }[] = [
  { value: 'vacancy', label: 'Вакансия' },
  { value: 'resume', label: 'Резюме' },
  { value: 'draft', label: 'Черновик сопроводительного' },
]

const LANGS: { value: LetterLang; label: string }[] = [
  { value: 'auto', label: 'как резюме' },
  { value: 'ru', label: 'RU' },
  { value: 'en', label: 'EN' },
]

const REVIEW_DEFAULT: FeedReviewSettings = {
  max_items: 50,
  skip_reviewed: true,
  no_tailor_platforms: ['hh'],
  confirm: { hide: true, priority: true, notes: true, delete: true, metadata: true },
}

const REVIEW_PLATFORMS = Object.entries(PLATFORM_LABELS)
  .filter(([id]) => id !== 'telegraph' && id !== 'manual')
  .map(([value, label]) => ({ value, label }))

interface Props {
  /** null — the dialog is closed. */
  state: { editing: LlmCommand | null } | null
  config: LlmConfig
  prompts: PromptOut[]
  saving: boolean
  onClose: () => void
  onSave: (command: LlmCommand, original: string | null) => void
  onDirtyChange?: (dirty: boolean) => void
}

/** The command editor (spec 055 §7.1): model, parameters, prompts and steps of one command. */
export function CommandEditor({ state, config, prompts, saving, onClose, onSave, onDirtyChange }: Props) {
  const blank = (): LlmCommand => ({
    id: '',
    name: '',
    description: '',
    kind: 'prompt',
    enabled: true,
    in_chat: null,
    provider: null,
    model: null,
    params: {},
    prompt: null,
    context: [],
    history: true,
    lang: 'auto',
    steps: {},
    review: null,
  })
  const [draft, setDraft] = useState<LlmCommand>(blank)
  const [step, setStep] = useState<string>('suggest')

  useEffect(() => {
    if (!state) return
    const next = state.editing ?? blank()
    setDraft(next)
    setStep(STEPS[next.kind as keyof typeof STEPS]?.[0] ?? '')
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when the dialog opens
  }, [state])

  const start = state?.editing ?? blank()
  const dirty = !!state && JSON.stringify(draft) !== JSON.stringify(start)
  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])
  const close = useDiscardGuard(dirty, onClose, { text: 'Изменения команды не сохранены.' })

  const original = state?.editing?.id ?? null
  const set = (patch: Partial<LlmCommand>) => setDraft({ ...draft, ...patch })
  const provider = config.providers.find((p) => p.id === draft.provider)
  const featureSteps = STEPS[draft.kind as keyof typeof STEPS]
  const steps = featureSteps ?? []
  const stepValue: LlmStep = draft.steps[step] ?? { prompt: null, model: null, params: {} }
  const review = draft.review ?? REVIEW_DEFAULT
  const reviewPlatforms = draft.review?.no_tailor_platforms ?? REVIEW_DEFAULT.no_tailor_platforms
  const reviewConfirm = draft.review?.confirm ?? REVIEW_DEFAULT.confirm
  const promptOptions = (kind: CommandKind, stepName?: string) =>
    prompts
      .filter((p) => p.for.length === 0 || p.for.includes(kind) || (stepName !== undefined && p.for.includes(`${kind}.${stepName}`)))
      .map((p) => ({ value: p.id, label: `${p.name || p.id}${p.builtin ? ' · встроенный' : ''}` }))
  const kindParts = KINDS.find((k) => k.value === draft.kind)
  const inChatOptions = [
    { value: 'default', label: 'по умолчанию' },
    ...(['prompt', 'cover_letter', 'tailor', 'interview'].includes(draft.kind)
      ? [{ value: 'yes', label: 'показывать' }]
      : []),
    { value: 'no', label: 'не показывать' },
  ]
  const inChatValue = draft.in_chat === null ? 'default' : draft.in_chat ? 'yes' : 'no'
  const setKind = (kind: CommandKind) => {
    const firstStep = STEPS[kind as keyof typeof STEPS]?.[0] ?? ''
    const nextSteps: Record<string, LlmStep> = {}
    for (const name of STEPS[kind as keyof typeof STEPS] ?? []) nextSteps[name] = draft.steps[name] ?? { prompt: null, model: null, params: {} }
    set({
      kind,
      prompt: null,
      context: kind === 'prompt' ? draft.context : [],
      history: kind === 'prompt' ? draft.history : false,
      lang: kind === 'cover_letter' ? draft.lang : 'auto',
      steps: nextSteps,
      review: kind === 'feed_review' ? (draft.review ?? REVIEW_DEFAULT) : null,
      in_chat: ['analyst', 'metadata', 'feed_review'].includes(kind) && draft.in_chat === true ? null : draft.in_chat,
    })
    setStep(firstStep)
  }
  const setStepValue = (patch: Partial<LlmStep>) =>
    set({ steps: { ...draft.steps, [step]: { ...stepValue, ...patch } } })
  const setReview = (patch: Partial<FeedReviewSettings>) => set({ review: { ...review, ...patch } })

  const id = draft.id.trim()
  const taken = !original && config.commands.some((c) => c.id === id)
  const idOk = /^[a-z0-9][a-z0-9_.-]*$/.test(id)
  const targetOk = draft.kind === 'prompt'
    ? (!draft.provider && !draft.model) || (!!draft.provider && !!draft.model)
    : !!draft.provider && !!draft.model
  const promptOk = draft.kind === 'prompt' ? !!draft.prompt : true
  const stepsOk = draft.kind === 'feed_review'
    ? steps.every((name) => !!draft.steps[name]?.prompt)
    : true
  const valid = idOk && !taken && targetOk && promptOk && stepsOk
  const warning = modelWarning(provider, draft.model)

  const clean = (): LlmCommand => {
    const common = {
      ...draft,
      id,
      name: draft.name.trim(),
      description: draft.description.trim(),
      provider: draft.provider || null,
      model: draft.model?.trim() || null,
    }
    if (draft.kind === 'prompt') {
      return { ...common, steps: {}, review: null, lang: 'auto' }
    }
    if (draft.kind === 'cover_letter') {
      return { ...common, context: [], history: false, steps: {}, review: null }
    }
    return {
      ...common,
      prompt: null,
      context: [],
      history: false,
      lang: 'auto',
      steps: Object.fromEntries(steps.map((name) => [name, {
        prompt: draft.steps[name]?.prompt ?? null,
        model: draft.steps[name]?.model?.trim() || null,
        params: draft.steps[name]?.params ?? {},
      }])),
      review: draft.kind === 'feed_review' ? review : null,
    }
  }

  return (
    <Modal opened={!!state} onClose={close} title={original ? `Команда ${original}` : 'Новая команда'} size="xl">
      <Stack gap="sm">
        <Group grow align="flex-start">
          <TextInput size="xs" label="id" required disabled={!!original} value={draft.id}
            description="латиница, цифры, «-», «_», «.»; не меняется"
            error={!idOk && draft.id ? 'латиница, цифры, «-», «_», «.»' : taken ? 'такой id уже есть' : undefined}
            onChange={(e) => set({ id: e.currentTarget.value })} />
          <TextInput size="xs" label="Название" value={draft.name} onChange={(e) => set({ name: e.currentTarget.value })} />
        </Group>
        <TextInput size="xs" label="Описание" value={draft.description} onChange={(e) => set({ description: e.currentTarget.value })} />
        <Group grow align="flex-start">
          <Select size="xs" label="Вид" allowDeselect={false} data={KINDS} value={draft.kind}
            onChange={(v) => v && setKind(v as CommandKind)} />
          <Select size="xs" label="Показывать в чате" allowDeselect={false} data={inChatOptions} value={inChatValue}
            description="по умолчанию: промпт — да, остальные — нет"
            onChange={(v) => set({ in_chat: v === 'default' ? null : v === 'yes' })} />
          <Switch size="xs" mt="lg" label="Включена" checked={draft.enabled}
            onChange={(e) => set({ enabled: e.currentTarget.checked })} />
        </Group>

        <Group grow align="flex-start">
          <Select size="xs" label="Провайдер" clearable={draft.kind === 'prompt'} placeholder={draft.kind === 'prompt' ? 'как в чате' : undefined}
            value={draft.provider}
            data={config.providers.map((p) => ({ value: p.id, label: `${p.name || p.id}${config.keys[p.id]?.set ? '' : ' — нет ключа'}` }))}
            onChange={(v) => {
              const next = config.providers.find((p) => p.id === v)
              const keep = (model: string | null) => (model && next?.models.some((m) => m.id === model) ? model : null)
              const steps = Object.fromEntries(Object.entries(draft.steps).map(([name, value]) => [name, { ...value, model: keep(value.model) }]))
              set({ provider: v, model: v ? (next?.models[0]?.id ?? '') : null, steps })
            }} />
          <Autocomplete size="xs" label="Модель" placeholder={draft.kind === 'prompt' ? 'как в чате' : 'id модели'}
            value={draft.model ?? ''} data={(provider?.models ?? []).map((m) => m.id)}
            onChange={(model) => set({ model })} />
        </Group>
        {warning && <Text size="xs" c="orange">{warning}</Text>}
        <ParamsEditor value={draft.params} onChange={(params) => set({ params })} known={config.known_params[provider?.protocol ?? 'openai'] ?? []}
          emptyText="Нет — работают умолчания провайдера." />
        <Text size="xs" c="dimmed">
          Умолчания провайдера: {paramsLine(provider?.params ?? {}) || 'нет'} · эффективные:{' '}
          {paramsLine(effectiveParams(provider, draft)) || '—'}
        </Text>

        {draft.kind === 'prompt' && (
          <>
            <Select size="xs" label="Промпт" placeholder="из библиотеки" data={promptOptions('prompt')} value={draft.prompt}
              onChange={(v) => set({ prompt: v })} searchable />
            <MultiSelect size="xs" label="Блоки контекста" data={CONTEXTS} value={draft.context}
              onChange={(v) => set({ context: v as ContextBlock[] })} />
            <Switch size="xs" label="Передавать историю чата" checked={draft.history}
              onChange={(e) => set({ history: e.currentTarget.checked })} />
          </>
        )}

        {draft.kind === 'cover_letter' && (
          <Group grow align="flex-start">
            <Select size="xs" label="Промпт" clearable placeholder="встроенный" data={promptOptions('cover_letter')}
              value={draft.prompt} onChange={(v) => set({ prompt: v })} searchable />
            <Select size="xs" label="Язык сопроводительного" allowDeselect={false} data={LANGS} value={draft.lang}
              onChange={(v) => v && set({ lang: v as LetterLang })} />
          </Group>
        )}

        {steps.length > 0 && (
          <Stack gap="sm">
            <Divider />
            <Text size="sm" fw={500}>Шаги: {kindParts?.label}</Text>
            {steps.length > 1 && (
              <SegmentedControl size="xs" value={step} onChange={setStep}
                data={steps.map((name) => ({ value: name, label: STEP_LABELS[name] ?? name }))} />
            )}
            <Select size="xs" label="Промпт шага" clearable placeholder="встроенный"
              data={promptOptions(draft.kind, step)}
              value={stepValue.prompt ?? null}
              error={draft.kind === 'feed_review' && !stepValue.prompt ? 'для разбора ленты промпт шага обязателен' : undefined}
              onChange={(v) => setStepValue({ prompt: v })} searchable />
            <Select size="xs" label="Своя модель" clearable placeholder="модель команды"
              data={steps.length ? (provider?.models ?? []).map((m) => ({ value: m.id, label: m.name || m.id })) : []}
              value={stepValue.model} onChange={(v) => setStepValue({ model: v })} searchable />
            <ParamsEditor value={stepValue.params} onChange={(params) => setStepValue({ params })}
              known={config.known_params[provider?.protocol ?? 'openai'] ?? []}
              label="Параметры шага" emptyText="Нет — работают параметры команды." />
            <Text size="xs" c="dimmed">
              Эффективные параметры шага: {paramsLine(effectiveParams(provider, draft, stepValue)) || '—'}
            </Text>
            <Text size="xs" c="dimmed">Пустой промпт и модель — берутся встроенный промпт и модель команды.</Text>
          </Stack>
        )}

        {draft.kind === 'feed_review' && (
          <Stack gap="sm">
            <Divider />
            <Group grow align="flex-start">
              <NumberInput size="xs" label="Вакансий за прогон" min={1} max={500}
                value={review.max_items}
                onChange={(v) => typeof v === 'number' && setReview({ max_items: v })} />
              <MultiSelect size="xs" label="Платформы без адаптации" data={REVIEW_PLATFORMS}
                value={reviewPlatforms}
                onChange={(v) => setReview({ no_tailor_platforms: v })} />
            </Group>
            <Switch size="xs" label="Пропускать уже разобранные"
              description="Без изменений у работодателя и состава группы"
              checked={review.skip_reviewed}
              onChange={(e) => setReview({ skip_reviewed: e.currentTarget.checked })} />
            <Text size="xs" fw={500}>Подтверждение действий</Text>
            <Group>
              {([
                ['hide', 'Скрытие'],
                ['priority', 'Приоритет'],
                ['notes', 'Заметки'],
                ['delete', 'Удаление'],
                ['metadata', 'Метаданные'],
              ] as const).map(([kind, label]) => (
                <Switch key={kind} size="xs" label={label}
                  checked={reviewConfirm[kind]}
                  onChange={(e) => setReview({ confirm: { ...reviewConfirm, [kind]: e.currentTarget.checked } })} />
              ))}
            </Group>
            {!reviewConfirm.delete && (
              <Alert color="red">
                Удаление без подтверждения: мусор будет удаляться сразу после решения, отменить
                удаление нельзя.
              </Alert>
            )}
          </Stack>
        )}

        <Group justify="flex-end">
          <Button size="xs" variant="subtle" onClick={close}>Отмена</Button>
          <Button size="xs" loading={saving} disabled={!valid} onClick={() => onSave(clean(), original)}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}
