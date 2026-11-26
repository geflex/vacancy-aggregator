import { ActionIcon, Alert, Badge, Button, Card, Checkbox, Group, Modal, PasswordInput, Select, Stack, Table, Text, TextInput, Title, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconKey, IconPencil, IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useState } from 'react'

import type { ApiError } from '../../api/client'
import { useLlmConfig, useSaveLlmConfig, useSetLlmKey } from '../../api/llm'
import { usePrompts } from '../../api/prompts'
import type { LlmConfig, LlmPreset, LlmProvider } from '../../api/types'
import { draftOf, paramsLine, type PresetDraft, presetTitle } from '../../lib/llm'
import { useDiscardGuard } from '../../lib/unsaved'
import { SaveErrors } from '../SettingsForm'
import { AnalystPresets, InterviewPresets, MetadataPresets, TailorPresets } from './AnalystPresets'
import { PresetFields } from './PresetFields'
import { QueryStatus } from '../QueryStatus'

/** Settings → «LLM»: providers with their keys, presets, the default preset (spec 015 §6). */
export function LlmTab({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const config = useLlmConfig()
  const prompts = usePrompts()
  const save = useSaveLlmConfig()
  const [provider, setProvider] = useState<{ editing: LlmProvider | null } | null>(null)
  const [preset, setPreset] = useState<{ editing: LlmPreset | null } | null>(null)
  const [keyFor, setKeyFor] = useState<LlmProvider | null>(null)
  // Unsaved prompts in the step-preset editors, one flag per list (spec 001 §8.0).
  const [analystDirty, setAnalystDirty] = useState(false)
  const [interviewDirty, setInterviewDirty] = useState(false)
  const [tailorDirty, setTailorDirty] = useState(false)
  const [metadataDirty, setMetadataDirty] = useState(false)
  const presetsDirty = analystDirty || interviewDirty || tailorDirty || metadataDirty
  useEffect(() => {
    onDirtyChange?.(presetsDirty)
  }, [presetsDirty, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])

  if (config.data === undefined) return <QueryStatus query={config} />
  const data = config.data

  const write = (patch: Partial<Pick<LlmConfig, 'providers' | 'presets' | 'default_preset'>>, message: string, onDone?: () => void) =>
    save.mutate(
      { providers: data.providers, presets: data.presets, default_preset: data.default_preset, version: data.version, ...patch },
      {
        onSuccess: () => {
          notifications.show({ message })
          onDone?.()
        },
      },
    )
  const reload = async () => {
    save.reset()
    await config.refetch()
  }

  const removeProvider = (p: LlmProvider) =>
    modals.openConfirmModal({
      title: `Удалить провайдера «${p.name || p.id}»?`,
      children: <Text size="sm">Пресеты этого провайдера нужно удалить раньше. Ключ в data/secrets.yaml останется.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => write({ providers: data.providers.filter((x) => x.id !== p.id) }, 'Провайдер удалён'),
    })
  const removePreset = (p: LlmPreset) =>
    modals.openConfirmModal({
      title: `Удалить пресет «${presetTitle(p)}»?`,
      children: <Text size="sm">История генераций с этим пресетом останется.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () =>
        write(
          { presets: data.presets.filter((x) => x.id !== p.id), default_preset: data.default_preset === p.id ? null : data.default_preset },
          'Пресет удалён',
        ),
    })

  return (
    <Stack gap="lg">
      {data.errors.length > 0 && (
        <Alert color="red" title="llm.yaml с ошибками — используется последняя валидная версия">
          {data.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      <SaveErrors error={save.error} onReload={reload} />

      <Card withBorder>
        <Group justify="space-between" mb="xs">
          <Title order={5}>Провайдеры</Title>
          <Button size="xs" variant="light" leftSection={<IconPlus size={14} />} onClick={() => setProvider({ editing: null })}>Провайдер</Button>
        </Group>
        <Text size="xs" c="dimmed" mb="sm">
          Протокол openai — любой OpenAI-совместимый API (OpenAI, Grok, DeepSeek, Qwen, Kimi, GLM…). Ключи хранятся в data/secrets.yaml (вне git); если ключа там нет — берётся переменная окружения.
        </Text>
        <Table.ScrollContainer minWidth={720}>
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Провайдер</Table.Th>
                <Table.Th>Протокол / адрес</Table.Th>
                <Table.Th>PDF</Table.Th>
                <Table.Th>Ключ API</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {data.providers.map((p) => {
                const key = data.keys[p.id]
                return (
                  <Table.Tr key={p.id}>
                    <Table.Td>
                      <Text size="sm">{p.name || p.id}</Text>
                      <Text size="xs" c="dimmed">{p.id}</Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{p.protocol}</Text>
                      <Text size="xs" c="dimmed">{p.base_url ?? 'api.anthropic.com'}</Text>
                    </Table.Td>
                    <Table.Td><Text size="sm">{p.pdf_input ? 'файлом' : 'текстом'}</Text></Table.Td>
                    <Table.Td>
                      <Group gap={6}>
                        {key?.set ? (
                          <Badge variant="light" color="green">задан {key.last4 ? `…${key.last4}` : ''} · {key.source === 'env' ? 'из окружения' : 'из настроек'}</Badge>
                        ) : (
                          <Badge variant="light" color="gray">не задан</Badge>
                        )}
                        <Button size="compact-xs" variant="subtle" leftSection={<IconKey size={12} />} onClick={() => setKeyFor(p)}>
                          {key?.source === 'settings' ? 'Заменить' : 'Задать'}
                        </Button>
                      </Group>
                      {p.api_key_env && <Text size="xs" c="dimmed">запас: ${p.api_key_env}</Text>}
                    </Table.Td>
                    <Table.Td>
                      <Group gap={4} justify="flex-end" wrap="nowrap">
                        <ActionIcon variant="subtle" color="gray" onClick={() => setProvider({ editing: p })}><IconPencil size={14} /></ActionIcon>
                        <ActionIcon variant="subtle" color="red" onClick={() => removeProvider(p)}><IconTrash size={14} /></ActionIcon>
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                )
              })}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>

      <Card withBorder>
        <Group justify="space-between" mb="xs">
          <Title order={5}>Пресеты</Title>
          <Group gap="xs">
            <Select size="xs" w={240} label="По умолчанию в диалоге отклика" value={data.default_preset} clearable
              data={data.presets.map((p) => ({ value: p.id, label: presetTitle(p) }))}
              onChange={(v) => write({ default_preset: v }, 'Пресет по умолчанию сохранён')} />
            <Button size="xs" variant="light" mt="lg" leftSection={<IconPlus size={14} />} disabled={data.providers.length === 0} onClick={() => setPreset({ editing: null })}>Пресет</Button>
          </Group>
        </Group>
        <Table.ScrollContainer minWidth={820}>
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Пресет</Table.Th>
                <Table.Th>Провайдер · модель</Table.Th>
                <Table.Th>Параметры</Table.Th>
                <Table.Th>Промпт</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {data.presets.map((p) => (
                <Table.Tr key={p.id}>
                  <Table.Td>
                    <Group gap={6}>
                      <Text size="sm">{presetTitle(p)}</Text>
                      {p.id === data.default_preset && <Badge size="xs" variant="light">по умолчанию</Badge>}
                    </Group>
                    <Text size="xs" c="dimmed">{p.id}</Text>
                  </Table.Td>
                  <Table.Td><Text size="sm">{p.provider} · {p.model}</Text></Table.Td>
                  <Table.Td><Text size="xs" c="dimmed">{paramsLine(p.params) || '—'}</Text></Table.Td>
                  <Table.Td><Text size="xs" c="dimmed">
                    {p.prompt
                      ? prompts.data?.prompts.find((x) => x.id === p.prompt)?.name || p.prompt
                      : 'встроенный'}
                  </Text></Table.Td>
                  <Table.Td>
                    <Group gap={4} justify="flex-end" wrap="nowrap">
                      <ActionIcon variant="subtle" color="gray" onClick={() => setPreset({ editing: p })}><IconPencil size={14} /></ActionIcon>
                      <ActionIcon variant="subtle" color="red" onClick={() => removePreset(p)}><IconTrash size={14} /></ActionIcon>
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>

      <AnalystPresets config={data} onDirtyChange={setAnalystDirty} />
      <InterviewPresets config={data} onDirtyChange={setInterviewDirty} />
      <TailorPresets config={data} onDirtyChange={setTailorDirty} />
      <MetadataPresets config={data} onDirtyChange={setMetadataDirty} />

      <ProviderModal state={provider} onClose={() => setProvider(null)} saving={save.isPending} existing={data.providers}
        onSave={(p, original) => {
          const providers = original ? data.providers.map((x) => (x.id === original ? p : x)) : [...data.providers, p]
          write({ providers }, 'Провайдер сохранён', () => setProvider(null))
        }} />
      <PresetModal state={preset} config={data} onClose={() => setPreset(null)} saving={save.isPending}
        onSave={(p, original) => {
          const presets = original ? data.presets.map((x) => (x.id === original ? p : x)) : [...data.presets, p]
          write({ presets }, 'Пресет сохранён', () => setPreset(null))
        }} />
      <KeyModal provider={keyFor} status={keyFor ? data.keys[keyFor.id] : undefined} onClose={() => setKeyFor(null)} />
    </Stack>
  )
}

const EMPTY_PROVIDER: LlmProvider = { id: '', name: '', protocol: 'openai', base_url: '', api_key_env: '', pdf_input: false }

function ProviderModal({ state, onClose, onSave, saving, existing }: {
  state: { editing: LlmProvider | null } | null
  onClose: () => void
  onSave: (p: LlmProvider, original: string | null) => void
  saving: boolean
  existing: LlmProvider[]
}) {
  const [p, setP] = useState<LlmProvider>(EMPTY_PROVIDER)
  useEffect(() => {
    if (state) setP(state.editing ?? EMPTY_PROVIDER)
  }, [state])
  const original = state?.editing?.id ?? null
  const taken = !original && existing.some((x) => x.id === p.id)
  const set = (patch: Partial<LlmProvider>) => setP({ ...p, ...patch })
  const clean = (): LlmProvider => ({ ...p, id: p.id.trim(), base_url: p.base_url?.trim() || null, api_key_env: p.api_key_env?.trim() || null })
  const dirty = !!state && JSON.stringify(p) !== JSON.stringify(state.editing ?? EMPTY_PROVIDER)
  const close = useDiscardGuard(dirty, onClose, { text: 'Изменения провайдера не сохранены.' })
  return (
    <Modal opened={!!state} onClose={close} title={original ? `Провайдер ${original}` : 'Новый провайдер'}>
      <Stack gap="sm">
        <Group grow>
          <TextInput label="id" required disabled={!!original} value={p.id} onChange={(e) => set({ id: e.currentTarget.value })} error={taken ? 'такой id уже есть' : undefined} />
          <TextInput label="Название" value={p.name} onChange={(e) => set({ name: e.currentTarget.value })} />
        </Group>
        <Select label="Протокол" allowDeselect={false} value={p.protocol} onChange={(v) => v && set({ protocol: v as LlmProvider['protocol'] })}
          data={[{ value: 'openai', label: 'openai — Chat Completions (OpenAI-совместимый)' }, { value: 'anthropic', label: 'anthropic — Messages API' }]} />
        <TextInput label="base_url" required={p.protocol === 'openai'} placeholder={p.protocol === 'anthropic' ? 'https://api.anthropic.com' : 'https://api.example.com/v1'}
          value={p.base_url ?? ''} onChange={(e) => set({ base_url: e.currentTarget.value })} />
        <TextInput label="Переменная окружения с ключом" description="запасной источник, если ключ не задан в настройках" placeholder="EXAMPLE_API_KEY"
          value={p.api_key_env ?? ''} onChange={(e) => set({ api_key_env: e.currentTarget.value })} />
        <Checkbox label="Принимает PDF файлом" description="иначе текст из PDF извлекается локально" checked={p.pdf_input} onChange={(e) => set({ pdf_input: e.currentTarget.checked })} />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <Button loading={saving} disabled={!p.id.trim() || taken || (p.protocol === 'openai' && !p.base_url?.trim())} onClick={() => onSave(clean(), original)}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}

function PresetModal({ state, config, onClose, onSave, saving }: {
  state: { editing: LlmPreset | null } | null
  config: LlmConfig
  onClose: () => void
  onSave: (p: LlmPreset, original: string | null) => void
  saving: boolean
}) {
  const blank = (): LlmPreset => ({ id: '', name: '', provider: config.providers[0]?.id ?? '', model: '', params: {}, prompt: null, pdf_input: null })
  const [head, setHead] = useState({ id: '', name: '' })
  const [draft, setDraft] = useState<PresetDraft>(draftOf(blank()))
  useEffect(() => {
    if (!state) return
    const p = state.editing ?? blank()
    setHead({ id: p.id, name: p.name })
    setDraft(draftOf(p))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when the dialog opens
  }, [state])
  const original = state?.editing?.id ?? null
  const taken = !original && config.presets.some((x) => x.id === head.id.trim())
  const start = state?.editing ?? blank()
  const dirty = !!state && (head.id !== start.id || head.name !== start.name || JSON.stringify(draft) !== JSON.stringify(draftOf(start)))
  const close = useDiscardGuard(dirty, onClose, { text: 'Изменения пресета не сохранены.' })
  return (
    <Modal opened={!!state} onClose={close} title={original ? `Пресет ${original}` : 'Новый пресет'} size="xl">
      <Stack gap="sm">
        <Group grow>
          <TextInput size="xs" label="id" required disabled={!!original} value={head.id} onChange={(e) => setHead({ ...head, id: e.currentTarget.value })}
            error={taken ? 'такой id уже есть' : undefined} />
          <TextInput size="xs" label="Название" value={head.name} onChange={(e) => setHead({ ...head, name: e.currentTarget.value })} />
        </Group>
        <PresetFields config={config} value={draft} onChange={setDraft} />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <Button loading={saving} disabled={!head.id.trim() || !draft.model.trim() || taken}
            onClick={() => onSave({ id: head.id.trim(), name: head.name.trim(), ...draft }, original)}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}

function KeyModal({ provider, status, onClose }: { provider: LlmProvider | null; status?: { set: boolean; source: string | null }; onClose: () => void }) {
  const setKey = useSetLlmKey()
  const [value, setValue] = useState('')
  useEffect(() => {
    setValue('')
    setKey.reset()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when another provider opens
  }, [provider])
  const close = useDiscardGuard(!!provider && value.trim() !== '', onClose, { text: 'Ключ не сохранён.' })
  if (!provider) return null
  const done = (message: string) => () => {
    notifications.show({ message })
    onClose()
  }
  return (
    <Modal opened onClose={close} title={`Ключ API · ${provider.name || provider.id}`}>
      <Stack gap="sm">
        <PasswordInput label="Ключ" placeholder="вставьте ключ" value={value} onChange={(e) => setValue(e.currentTarget.value)} data-autofocus autoComplete="off" />
        <Text size="xs" c="dimmed">Сохраняется в data/secrets.yaml (права 0600, вне git). Целиком больше нигде не показывается.</Text>
        {setKey.error && <Alert color="red">{(setKey.error as ApiError).message}</Alert>}
        <Group justify="space-between">
          {status?.source === 'settings' ? (
            <Tooltip label={provider.api_key_env ? `останется запас из $${provider.api_key_env}, если он задан` : 'генерация с этим провайдером станет недоступна'}>
              <Button variant="subtle" color="red" loading={setKey.isPending}
                onClick={() => setKey.mutate({ provider: provider.id, value: null }, { onSuccess: done('Ключ удалён') })}>Удалить ключ</Button>
            </Tooltip>
          ) : <span />}
          <Group gap="xs">
            <Button variant="subtle" onClick={close}>Отмена</Button>
            <Button disabled={!value.trim()} loading={setKey.isPending}
              onClick={() => setKey.mutate({ provider: provider.id, value }, { onSuccess: done('Ключ сохранён') })}>Сохранить</Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  )
}
