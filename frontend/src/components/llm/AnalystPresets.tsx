import { ActionIcon, Autocomplete, Button, Card, Group, SegmentedControl, Select, Stack, Text, Textarea, TextInput, Title } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'

import { useSaveLlmConfig } from '../../api/llm'
import type { AnalystPreset, AnalystStep, LlmConfig } from '../../api/types'
import { paramsLine, presetTitle } from '../../lib/llm'
import { ItemAccordion } from '../ItemAccordion'
import { ParamsEditor } from './ParamsEditor'

const STEPS: { value: AnalystStep; label: string }[] = [
  { value: 'generate_sql', label: 'Запрос (generate_sql)' },
  { value: 'answer', label: 'Ответ (answer)' },
]
const NEW = '__new__'

/** Settings → «LLM» → presets of the analyst (spec 025 §6, §7.2): provider, model, params and a
 * system prompt per step; empty — the built-in one. */
export function AnalystPresets({ config }: { config: LlmConfig }) {
  const save = useSaveLlmConfig()
  const [open, setOpen] = useState<string | null>(null)
  const [adding, setAdding] = useState<AnalystPreset | null>(null)
  const presets = config.analyst_presets

  const write = (analyst_presets: AnalystPreset[], default_analyst_preset: string | null, message: string, onDone?: () => void) =>
    save.mutate(
      {
        providers: config.providers,
        presets: config.presets,
        default_preset: config.default_preset,
        version: config.version,
        analyst_presets,
        default_analyst_preset,
      },
      {
        onSuccess: () => {
          notifications.show({ message })
          onDone?.()
        },
      },
    )
  const add = () => {
    setAdding({ id: '', name: '', provider: config.providers[0]?.id ?? '', model: '', params: { max_tokens: 2000, temperature: 0 }, prompts: {} })
    setOpen(NEW)
  }
  const remove = (p: AnalystPreset) =>
    modals.openConfirmModal({
      title: `Удалить пресет аналитика «${presetTitle(p)}»?`,
      children: <Text size="sm">Журнал вопросов с этим пресетом останется.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () =>
        write(
          presets.filter((x) => x.id !== p.id),
          config.default_analyst_preset === p.id ? null : config.default_analyst_preset,
          'Пресет удалён',
        ),
    })

  const items = adding ? [...presets, adding] : presets
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs" align="flex-end">
        <Title order={5}>Пресеты аналитика</Title>
        <Group gap="xs" align="flex-end">
          <Select size="xs" w={240} label="По умолчанию в «Аналитике»" value={config.default_analyst_preset} clearable
            data={presets.map((p) => ({ value: p.id, label: presetTitle(p) }))}
            onChange={(v) => write(presets, v, 'Пресет по умолчанию сохранён')} />
          <Button size="xs" variant="light" leftSection={<IconPlus size={14} />} disabled={config.providers.length === 0 || !!adding} onClick={add}>Пресет</Button>
        </Group>
      </Group>
      <Text size="xs" c="dimmed" mb="sm">
        Шаг «Запрос» пишет SQL по вопросу, «Ответ» — вывод по результату. Описание схемы базы добавляется к промпту запроса всегда; пустой промпт — встроенный.
      </Text>
      {items.length === 0 && <Text size="sm" c="dimmed">Пресетов нет — аналитик недоступен.</Text>}
      <ItemAccordion
        items={items}
        keyOf={(p) => (p === adding ? NEW : p.id)}
        value={open}
        onChange={(v) => {
          if (open === NEW && v !== NEW) setAdding(null)
          setOpen(v)
        }}
        title={(p) => (p === adding ? 'Новый пресет' : presetTitle(p))}
        summary={(p) => [
          `${p.provider} · ${p.model || '—'}`,
          paramsLine(p.params),
          Object.values(p.prompts).some((x) => x?.trim()) ? 'свои промпты' : 'встроенные промпты',
          p.id === config.default_analyst_preset ? 'по умолчанию' : '',
        ].filter(Boolean).join(' · ')}
        actions={(p) => (p === adding ? null : (
          <ActionIcon variant="subtle" color="red" onClick={() => remove(p)} aria-label="Удалить пресет"><IconTrash size={14} /></ActionIcon>
        ))}
      >
        {(p) => (
          <PresetEditor key={`${p === adding ? NEW : p.id}:${config.version}`} preset={p} isNew={p === adding} config={config} saving={save.isPending}
            onCancel={() => {
              setAdding(null)
              setOpen(null)
            }}
            onSave={(next) => {
              const list = p === adding ? [...presets, next] : presets.map((x) => (x.id === p.id ? next : x))
              const isFirst = presets.length === 0
              write(list, isFirst ? next.id : config.default_analyst_preset, 'Пресет сохранён', () => {
                setAdding(null)
                setOpen(next.id)
              })
            }} />
        )}
      </ItemAccordion>
    </Card>
  )
}

function PresetEditor({ preset, isNew, config, saving, onSave, onCancel }: {
  preset: AnalystPreset
  isNew: boolean
  config: LlmConfig
  saving: boolean
  onSave: (p: AnalystPreset) => void
  onCancel: () => void
}) {
  const [p, setP] = useState(preset)
  const [step, setStep] = useState<AnalystStep>('generate_sql')
  const set = (patch: Partial<AnalystPreset>) => setP({ ...p, ...patch })
  const provider = config.providers.find((x) => x.id === p.provider)
  const models = [...new Set([...config.analyst_presets, ...config.presets].filter((x) => x.provider === p.provider).map((x) => x.model))]
  const taken = isNew && config.analyst_presets.some((x) => x.id === p.id.trim())
  const prompt = p.prompts[step] ?? ''
  const builtIn = config.default_analyst_prompts[step]
  const changed = JSON.stringify(p) !== JSON.stringify(preset)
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
          <SegmentedControl size="xs" value={step} onChange={(v) => setStep(v as AnalystStep)} data={STEPS} />
        </Group>
        <Textarea size="xs" autosize minRows={4} maxRows={16} resize="vertical" placeholder={builtIn} value={prompt}
          description={step === 'generate_sql'
            ? 'Пусто — встроенный (показан серым). В своём промпте оставьте правило «ответ — только вызов инструмента SqlDraft»: модели с рассуждениями без него чаще отвечают текстом'
            : 'Пусто — встроенный (показан серым)'}
          onChange={(e) => set({ prompts: { ...p.prompts, [step]: e.currentTarget.value } })} />
        {step === 'generate_sql' && prompt.trim() && !prompt.includes('SqlDraft') && (
          <Text size="xs" c="orange.8">
            В промпте нет SqlDraft. Добавьте правило «Ответ — всегда вызов инструмента SqlDraft (reasoning, sql или cannot_answer), без текста вокруг» — как во встроенном.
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
