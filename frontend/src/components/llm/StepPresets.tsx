import { ActionIcon, Autocomplete, Button, Card, Group, SegmentedControl, Select, Stack, Text, Textarea, TextInput, Title } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconPlus, IconTrash } from '@tabler/icons-react'
import { type ReactNode, useCallback, useEffect, useState } from 'react'

import { useSaveLlmConfig } from '../../api/llm'
import type { LlmConfig } from '../../api/types'
import { paramsLine, presetTitle } from '../../lib/llm'
import { ItemAccordion } from '../ItemAccordion'
import { ParamsEditor } from './ParamsEditor'

/** A preset of an agent: one model, a system prompt per step (specs 025 §6, 026 §9). */
export interface StepPreset {
  id: string
  name: string
  provider: string
  model: string
  params: Record<string, unknown>
  prompts: Partial<Record<string, string>>
}

/** What tells one kind of step presets from another: where they live in `llm.yaml` and the words. */
export interface StepPresetKind {
  title: string
  /** «По умолчанию в …» */
  defaultLabel: string
  help: ReactNode
  empty: string
  /** What stays when a preset is deleted. */
  deleteNote: string
  steps: { value: string; label: string }[]
  newParams: Record<string, unknown>
  presets: (c: LlmConfig) => StepPreset[]
  defaultId: (c: LlmConfig) => string | null
  builtIn: (c: LlmConfig) => Record<string, string>
  /** The body fields of `PUT /llm` for this kind. */
  body: (presets: StepPreset[], defaultId: string | null) => Record<string, unknown>
  /** A step answered by a tool call: its prompt must keep the rule (spec 025 §6.1). */
  tools?: Record<string, { name: string; rule: string }>
}

const NEW = '__new__'

/** Settings → «LLM» → presets of an agent: provider, model, params and a system prompt per step;
 * empty — the built-in one. */
export function StepPresets({ config, kind, onDirtyChange }: {
  config: LlmConfig
  kind: StepPresetKind
  onDirtyChange?: (dirty: boolean) => void
}) {
  const save = useSaveLlmConfig()
  const [open, setOpen] = useState<string | null>(null)
  const [adding, setAdding] = useState<StepPreset | null>(null)
  // Open editors of this list keep their drafts; any of them unsaved is a draft of the page.
  const [dirtyEditors, setDirtyEditors] = useState<Set<string>>(new Set())
  const dirty = dirtyEditors.size > 0
  const report = useCallback((key: string, value: boolean) => {
    setDirtyEditors((prev) => {
      if (prev.has(key) === value) return prev
      const next = new Set(prev)
      if (value) next.add(key)
      else next.delete(key)
      return next
    })
  }, [])
  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])
  const presets = kind.presets(config)
  const defaultId = kind.defaultId(config)

  const write = (list: StepPreset[], newDefault: string | null, message: string, onDone?: () => void) =>
    save.mutate(
      {
        providers: config.providers,
        presets: config.presets,
        default_preset: config.default_preset,
        version: config.version,
        ...kind.body(list, newDefault),
      },
      {
        onSuccess: () => {
          notifications.show({ message })
          onDone?.()
        },
      },
    )
  const add = () => {
    setAdding({ id: '', name: '', provider: config.providers[0]?.id ?? '', model: '', params: { ...kind.newParams }, prompts: {} })
    setOpen(NEW)
  }
  const remove = (p: StepPreset) =>
    modals.openConfirmModal({
      title: `Удалить пресет «${presetTitle(p)}»?`,
      children: <Text size="sm">{kind.deleteNote}</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => write(presets.filter((x) => x.id !== p.id), defaultId === p.id ? null : defaultId, 'Пресет удалён'),
    })

  const items = adding ? [...presets, adding] : presets
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs" align="flex-end">
        <Title order={5}>{kind.title}</Title>
        <Group gap="xs" align="flex-end">
          <Select size="xs" w={240} label={kind.defaultLabel} value={defaultId} clearable
            data={presets.map((p) => ({ value: p.id, label: presetTitle(p) }))}
            onChange={(v) => write(presets, v, 'Пресет по умолчанию сохранён')} />
          <Button size="xs" variant="light" leftSection={<IconPlus size={14} />} disabled={config.providers.length === 0 || !!adding} onClick={add}>Пресет</Button>
        </Group>
      </Group>
      <Text size="xs" c="dimmed" mb="sm">{kind.help}</Text>
      {items.length === 0 && <Text size="sm" c="dimmed">{kind.empty}</Text>}
      <ItemAccordion
        items={items}
        keyOf={(p) => (p === adding ? NEW : p.id)}
        value={open}
        // Another item opened: the new one stays in the list with its fields (spec 001 §8.0).
        onChange={setOpen}
        title={(p) => (p === adding ? 'Новый пресет' : presetTitle(p))}
        summary={(p) => [
          `${p.provider} · ${p.model || '—'}`,
          paramsLine(p.params),
          Object.values(p.prompts).some((x) => x?.trim()) ? 'свои промпты' : 'встроенные промпты',
          p.id === defaultId ? 'по умолчанию' : '',
        ].filter(Boolean).join(' · ')}
        actions={(p) => (p === adding ? null : (
          <ActionIcon variant="subtle" color="red" onClick={() => remove(p)} aria-label="Удалить пресет"><IconTrash size={14} /></ActionIcon>
        ))}
      >
        {(p) => (
          <PresetEditor key={`${p === adding ? NEW : p.id}:${config.version}`} preset={p} isNew={p === adding} config={config} kind={kind}
            dirtyKey={p === adding ? NEW : p.id} onDirtyChange={report} saving={save.isPending}
            onCancel={() => {
              setAdding(null)
              setOpen(null)
            }}
            onSave={(next) => {
              const list = p === adding ? [...presets, next] : presets.map((x) => (x.id === p.id ? next : x))
              write(list, presets.length === 0 ? next.id : defaultId, 'Пресет сохранён', () => {
                setAdding(null)
                setOpen(next.id)
              })
            }} />
        )}
      </ItemAccordion>
    </Card>
  )
}

function PresetEditor({ preset, isNew, config, kind, dirtyKey, onDirtyChange, saving, onSave, onCancel }: {
  preset: StepPreset
  isNew: boolean
  config: LlmConfig
  kind: StepPresetKind
  dirtyKey: string
  onDirtyChange: (key: string, dirty: boolean) => void
  saving: boolean
  onSave: (p: StepPreset) => void
  onCancel: () => void
}) {
  const [p, setP] = useState(preset)
  const [step, setStep] = useState(kind.steps[0].value)
  const set = (patch: Partial<StepPreset>) => setP({ ...p, ...patch })
  const provider = config.providers.find((x) => x.id === p.provider)
  const others = [...kind.presets(config), ...config.presets].filter((x) => x.provider === p.provider)
  const models = [...new Set(others.map((x) => x.model))]
  const taken = isNew && kind.presets(config).some((x) => x.id === p.id.trim())
  const prompt = p.prompts[step] ?? ''
  const builtIn = kind.builtIn(config)[step] ?? ''
  const tool = kind.tools?.[step]
  const changed = JSON.stringify(p) !== JSON.stringify(preset)
  useEffect(() => {
    onDirtyChange(dirtyKey, changed)
  }, [changed, dirtyKey, onDirtyChange])
  useEffect(() => () => onDirtyChange(dirtyKey, false), [dirtyKey, onDirtyChange])
  return (
    <Stack gap="sm">
      <Group grow align="flex-start">
        <TextInput size="xs" label="id" required disabled={!isNew} value={p.id} onChange={(e) => set({ id: e.currentTarget.value })}
          error={taken ? 'такой id уже есть' : undefined} />
        <TextInput size="xs" label="Название" value={p.name} onChange={(e) => set({ name: e.currentTarget.value })} />
      </Group>
      <Group grow align="flex-start">
        <Select size="xs" label="Провайдер" allowDeselect={false} value={p.provider} onChange={(v) => v && set({ provider: v })}
          data={config.providers.map((x) => ({ value: x.id, label: `${x.name || x.id}${config.keys[x.id]?.set ? '' : ' — нет ключа'}` }))} />
        <Autocomplete size="xs" label="Модель" value={p.model} data={models} onChange={(model) => set({ model })} />
      </Group>
      <ParamsEditor value={p.params} onChange={(params) => set({ params })} known={config.known_params[provider?.protocol ?? 'openai'] ?? []} />
      <Stack gap={4}>
        <Group justify="space-between">
          <Text size="xs" fw={500}>Системный промпт шага</Text>
          <SegmentedControl size="xs" value={step} onChange={setStep} data={kind.steps} />
        </Group>
        <Textarea size="xs" autosize minRows={4} maxRows={16} resize="vertical" placeholder={builtIn} value={prompt}
          description={tool
            ? `Пусто — встроенный (показан серым). В своём промпте оставьте правило «${tool.rule}»: модели с рассуждениями без него чаще отвечают текстом`
            : 'Пусто — встроенный (показан серым)'}
          onChange={(e) => set({ prompts: { ...p.prompts, [step]: e.currentTarget.value } })} />
        {tool && prompt.trim() && !prompt.includes(tool.name) && (
          <Text size="xs" c="orange.8">
            В промпте нет {tool.name}. Добавьте правило «{tool.rule}» — как во встроенном.
          </Text>
        )}
        <Group>
          {prompt.trim() ? (
            <Button size="compact-xs" variant="subtle" onClick={() => set({ prompts: { ...p.prompts, [step]: '' } })}>Вернуть встроенный</Button>
          ) : (
            <Button size="compact-xs" variant="subtle" onClick={() => set({ prompts: { ...p.prompts, [step]: builtIn } })}>Взять встроенный за основу</Button>
          )}
        </Group>
      </Stack>
      <Group justify="flex-end">
        {isNew && <Button size="xs" variant="subtle" onClick={onCancel}>Отмена</Button>}
        {!isNew && changed && <Button size="xs" variant="subtle" onClick={() => setP(preset)}>Отменить правки</Button>}
        <Button size="xs" loading={saving} disabled={!p.id.trim() || !p.model.trim() || taken || !changed}
          onClick={() => onSave({ ...p, id: p.id.trim(), name: p.name.trim(), model: p.model.trim() })}>Сохранить</Button>
      </Group>
    </Stack>
  )
}
