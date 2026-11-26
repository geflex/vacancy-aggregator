import { Autocomplete, Group, SegmentedControl, Select, Stack, Text } from '@mantine/core'

import { usePrompts } from '../../api/prompts'
import type { LlmConfig } from '../../api/types'
import type { PresetDraft } from '../../lib/llm'
import { ParamsEditor } from './ParamsEditor'

/** Provider, model, PDF input, parameters and system prompt of a preset (spec 015 §2.2):
 * the same fields in the cover-letter dialog and on the settings tab. */
export function PresetFields({ config, value, onChange }: { config: LlmConfig; value: PresetDraft; onChange: (v: PresetDraft) => void }) {
  const prompts = usePrompts()
  const provider = config.providers.find((p) => p.id === value.provider)
  const set = (patch: Partial<PresetDraft>) => onChange({ ...value, ...patch })
  const models = [...new Set(config.presets.filter((p) => p.provider === value.provider).map((p) => p.model))]
  return (
    <Stack gap="sm">
      <Group grow align="flex-start">
        <Select size="xs" label="Провайдер" allowDeselect={false} value={value.provider} onChange={(v) => v && set({ provider: v })}
          data={config.providers.map((p) => ({ value: p.id, label: `${p.name || p.id}${config.keys[p.id]?.set ? '' : ' — нет ключа'}` }))} />
        <Autocomplete size="xs" label="Модель" value={value.model} data={models} onChange={(model) => set({ model })} />
      </Group>
      <Group gap="xs">
        <Text size="xs">PDF-резюме</Text>
        <SegmentedControl size="xs" value={value.pdf_input === null ? 'auto' : value.pdf_input ? 'file' : 'text'}
          onChange={(v) => set({ pdf_input: v === 'auto' ? null : v === 'file' })}
          data={[
            { value: 'auto', label: `как у провайдера (${provider?.pdf_input ? 'файлом' : 'текстом'})` },
            { value: 'file', label: 'файлом' },
            { value: 'text', label: 'текстом' },
          ]} />
      </Group>
      <ParamsEditor value={value.params} onChange={(params) => set({ params })} known={config.known_params[provider?.protocol ?? 'openai'] ?? []} />
      <Select size="xs" label="Системный промпт" clearable placeholder="встроенный"
        description="Из библиотеки промптов; пусто — встроенный"
        data={(prompts.data?.prompts ?? []).map((p) => ({
          value: p.id,
          label: `${p.name || p.id}${p.builtin ? ' · встроенный' : ''}`,
        }))}
        value={value.prompt} onChange={(v) => set({ prompt: v })} />
    </Stack>
  )
}
