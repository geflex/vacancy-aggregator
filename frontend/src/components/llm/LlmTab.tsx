import { ActionIcon, Alert, Badge, Button, Card, Checkbox, Group, Modal, NumberInput, PasswordInput, Select, Stack, Switch, Table, TagsInput, Text, TextInput, Title, Tooltip } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { IconKey, IconPencil, IconPlus, IconTrash } from '@tabler/icons-react'
import { useEffect, useState } from 'react'

import type { ApiError } from '../../api/client'
import { useLlmConfig, useSaveLlmConfig, useSetLlmKey } from '../../api/llm'
import { usePrompts } from '../../api/prompts'
import type { CommandKind, LlmCommand, LlmConfig, LlmConfigWrite, LlmDefaults, LlmProvider } from '../../api/types'
import { commandTitle, KIND_LABEL, modelWarning, paramsLine } from '../../lib/llm'
import { useDiscardGuard } from '../../lib/unsaved'
import { SaveErrors } from '../SettingsForm'
import { QueryStatus } from '../QueryStatus'
import { CommandEditor } from './CommandEditor'
import { ParamsEditor } from './ParamsEditor'

const DEFAULT_KINDS: { key: keyof Omit<LlmDefaults, 'chat'>; label: string }[] = [
  { key: 'cover_letter', label: 'Отклик' },
  { key: 'tailor', label: 'Адаптация резюме' },
  { key: 'interview', label: 'Подготовка к собеседованию' },
  { key: 'analyst', label: 'Аналитик' },
  { key: 'metadata', label: 'Дозаполнение метаданных' },
]

/** Settings → «LLM»: commands, defaults, context limits, providers with their keys (spec 055 §7.1). */
export function LlmTab({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const config = useLlmConfig()
  const prompts = usePrompts()
  const save = useSaveLlmConfig()
  const [provider, setProvider] = useState<{ editing: LlmProvider | null } | null>(null)
  const [command, setCommand] = useState<{ editing: LlmCommand | null } | null>(null)
  const [keyFor, setKeyFor] = useState<LlmProvider | null>(null)
  const [providerDirty, setProviderDirty] = useState(false)
  const [commandDirty, setCommandDirty] = useState(false)
  const [kind, setKind] = useState<CommandKind | null>(null)
  const [search, setSearch] = useState('')
  const dirty = providerDirty || commandDirty
  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])

  if (config.data === undefined) return <QueryStatus query={config} />
  const data = config.data

  const write = (patch: Partial<LlmConfigWrite>, message: string, onDone?: () => void) =>
    save.mutate(
      {
        providers: data.providers,
        commands: data.commands,
        defaults: data.defaults,
        limits: data.limits,
        version: data.version,
        ...patch,
      },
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
      children: <Text size="sm">Команды этого провайдера нужно удалить или перевести на другого раньше. Ключ в data/secrets.yaml останется.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => write({ providers: data.providers.filter((x) => x.id !== p.id) }, 'Провайдер удалён'),
    })
  const removeCommand = (c: LlmCommand) => {
    const defaults = { ...data.defaults }
    for (const { key } of DEFAULT_KINDS) if (defaults[key] === c.id) defaults[key] = null
    modals.openConfirmModal({
      title: `Удалить команду «${commandTitle(c)}»?`,
      children: <Text size="sm">История генераций останется. Если команда была умолчанием вида, умолчание очистится.</Text>,
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => write({ commands: data.commands.filter((x) => x.id !== c.id), defaults }, 'Команда удалена'),
    })
  }
  const setChat = (chat: LlmDefaults['chat']) => write({ defaults: { ...data.defaults, chat } }, 'Умолчание чата сохранено')
  const setDefault = (key: keyof Omit<LlmDefaults, 'chat'>, value: string | null) =>
    write({ defaults: { ...data.defaults, [key]: value } }, 'Умолчание сохранено')
  const setLimit = (key: keyof LlmConfig['limits'], value: number) =>
    write({ limits: { ...data.limits, [key]: value } }, 'Ограничения сохранены')

  const query = search.trim().toLowerCase()
  const shownCommands = data.commands.filter((c) =>
    (!kind || c.kind === kind) &&
    (!query || c.id.toLowerCase().includes(query) || c.name.toLowerCase().includes(query)),
  )
  const promptsById = new Map((prompts.data?.prompts ?? []).map((p) => [p.id, p]))
  const promptLabel = (id: string | null | undefined) => (id ? promptsById.get(id)?.name || id : 'встроенный')
  const commandSource = (c: LlmCommand) => {
    if (c.kind === 'prompt') return c.prompt ? promptLabel(c.prompt) : '—'
    if (c.kind === 'cover_letter') return c.prompt ? promptLabel(c.prompt) : 'встроенный промпт письма'
    return Object.entries(c.steps)
      .map(([step, value]) => `${step}: ${value.prompt ? promptLabel(value.prompt) : 'встроенный'}`)
      .join('; ') || 'встроенные промпты'
  }
  const inChatLabel = (c: LlmCommand) => {
    if (c.in_chat !== null) return c.in_chat ? 'да' : 'нет'
    return c.kind === 'prompt' ? 'по умолчанию (да)' : 'по умолчанию (нет)'
  }
  const chatProvider = data.providers.find((p) => p.id === data.defaults.chat?.provider)
  const chatModelWarning = modelWarning(chatProvider, data.defaults.chat?.model)

  return (
    <Stack gap="lg">
      {data.errors.length > 0 && (
        <Alert color="red" title="llm.yaml с ошибками — используется последняя валидная версия">
          {data.errors.map((e) => <Text key={e} size="sm">{e}</Text>)}
        </Alert>
      )}
      {data.warnings.length > 0 && (
        <Alert color="yellow" title="Предупреждения llm.yaml">
          {data.warnings.map((w) => <Text key={w} size="sm">{w}</Text>)}
        </Alert>
      )}
      <SaveErrors error={save.error} onReload={reload} />

      <Card withBorder>
        <Group justify="space-between" mb="xs">
          <Title order={5}>Команды</Title>
          <Group gap="xs">
            <TextInput size="xs" w={220} placeholder="Поиск по названию или id" value={search}
              onChange={(e) => setSearch(e.currentTarget.value)} />
            <Select size="xs" w={190} placeholder="Все виды" clearable value={kind} onChange={(v) => setKind(v as CommandKind | null)}
              data={Object.entries(KIND_LABEL).map(([value, label]) => ({ value, label }))} />
            <Button size="xs" variant="light" leftSection={<IconPlus size={14} />}
              onClick={() => setCommand({ editing: null })}>Команда</Button>
          </Group>
        </Group>
        <Table.ScrollContainer minWidth={980}>
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Команда</Table.Th>
                <Table.Th>Вид</Table.Th>
                <Table.Th>Провайдер · модель</Table.Th>
                <Table.Th>Шаги / промпты</Table.Th>
                <Table.Th>В чате</Table.Th>
                <Table.Th>Включена</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {shownCommands.map((c) => (
                <Table.Tr key={c.id}>
                  <Table.Td>
                    <Text size="sm">{commandTitle(c)}</Text>
                    <Text size="xs" c="dimmed">{c.id}</Text>
                  </Table.Td>
                  <Table.Td><Text size="sm">{KIND_LABEL[c.kind]}</Text></Table.Td>
                  <Table.Td><Text size="sm">{c.provider ? `${c.provider} · ${c.model ?? '—'}` : 'по выбору чата'}</Text></Table.Td>
                  <Table.Td maw={280}>
                    <Tooltip label={commandSource(c)} multiline maw={420} openDelay={400}>
                      <Text size="xs" c="dimmed" lineClamp={2}>{commandSource(c)}</Text>
                    </Tooltip>
                  </Table.Td>
                  <Table.Td><Text size="sm">{inChatLabel(c)}</Text></Table.Td>
                  <Table.Td>
                    <Switch size="xs" checked={c.enabled}
                      onChange={(e) => write({
                        commands: data.commands.map((x) => (x.id === c.id ? { ...x, enabled: e.currentTarget.checked } : x)),
                      }, 'Команда сохранена')} />
                  </Table.Td>
                  <Table.Td>
                    <Group gap={4} justify="flex-end" wrap="nowrap">
                      <ActionIcon variant="subtle" color="gray" onClick={() => setCommand({ editing: c })} aria-label="Изменить"><IconPencil size={14} /></ActionIcon>
                      <ActionIcon variant="subtle" color="red" onClick={() => removeCommand(c)} aria-label="Удалить"><IconTrash size={14} /></ActionIcon>
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
              {shownCommands.length === 0 && (
                <Table.Tr><Table.Td colSpan={7}><Text size="sm" c="dimmed" ta="center" py="md">Команд нет</Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>

      <Card withBorder>
        <Title order={5} mb="sm">Умолчания</Title>
        <Group grow align="flex-start">
          <Select size="xs" label="Чат: провайдер" clearable placeholder="первый провайдер" value={data.defaults.chat?.provider ?? null}
            data={data.providers.map((p) => ({ value: p.id, label: p.name || p.id }))}
            onChange={(v) => {
              if (!v) return setChat(null)
              const p = data.providers.find((x) => x.id === v)
              setChat({ provider: v, model: p?.models[0]?.id ?? '' })
            }} />
          <Select size="xs" label="Чат: модель" searchable allowDeselect={false} placeholder="первая модель"
            value={data.defaults.chat?.model ?? null}
            data={(chatProvider?.models ?? []).map((m) => ({ value: m.id, label: m.name || m.id }))}
            onChange={(v) => data.defaults.chat && v && setChat({ ...data.defaults.chat, model: v })} />
        </Group>
        {chatModelWarning && <Text size="xs" c="orange" mt={4}>{chatModelWarning}. Выберите модель из списка или добавьте её провайдеру.</Text>}
        <Group grow align="flex-start" mt="sm">
          {DEFAULT_KINDS.map(({ key, label }) => (
            <Select key={key} size="xs" label={label} clearable placeholder="первая включённая"
              value={data.defaults[key]}
              data={data.commands.filter((c) => c.kind === key && c.enabled).map((c) => ({ value: c.id, label: commandTitle(c) }))}
              onChange={(v) => setDefault(key, v)} />
          ))}
        </Group>
        <Text size="xs" c="dimmed" mt="xs">
          Нет умолчания — берётся первая включённая команда вида; разбор ленты запускает единственную включённую команду.
        </Text>
      </Card>

      <Card withBorder>
        <Title order={5} mb="sm">Ограничения контекста, символов</Title>
        <Group grow align="flex-start">
          {([
            ['history_chars', 'История после /clear'],
            ['vacancy_chars', 'Описание вакансии'],
            ['resume_chars', 'Резюме'],
            ['draft_chars', 'Черновик сопроводительного'],
          ] as const).map(([key, label]) => (
            <NumberInput key={key} size="xs" label={label} min={1000} step={1000}
              value={data.limits[key]} onChange={(v) => typeof v === 'number' && setLimit(key, v)} />
          ))}
        </Group>
      </Card>

      <Card withBorder>
        <Group justify="space-between" mb="xs">
          <Title order={5}>Провайдеры</Title>
          <Button size="xs" variant="light" leftSection={<IconPlus size={14} />} onClick={() => setProvider({ editing: null })}>Провайдер</Button>
        </Group>
        <Text size="xs" c="dimmed" mb="sm">
          Протокол openai — любой OpenAI-совместимый API (OpenAI, Grok, DeepSeek, Qwen, Kimi, GLM…). Ключи хранятся в data/secrets.yaml (вне git); если ключа там нет — берётся переменная окружения.
        </Text>
        <Table.ScrollContainer minWidth={820}>
          <Table verticalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Провайдер</Table.Th>
                <Table.Th>Протокол / адрес</Table.Th>
                <Table.Th>PDF</Table.Th>
                <Table.Th>Умолчания параметров</Table.Th>
                <Table.Th>Модели</Table.Th>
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
                    <Table.Td maw={220}><Text size="xs" c="dimmed" lineClamp={2}>{paramsLine(p.params) || '—'}</Text></Table.Td>
                    <Table.Td maw={200}><Text size="xs" c="dimmed" lineClamp={2}>{p.models.map((m) => m.id).join(', ') || 'любая'}</Text></Table.Td>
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

      <ProviderModal state={provider} onClose={() => setProvider(null)} saving={save.isPending} existing={data.providers}
        known={data.known_params} onDirtyChange={setProviderDirty}
        onSave={(p, original) => {
          const providers = original ? data.providers.map((x) => (x.id === original ? p : x)) : [...data.providers, p]
          write({ providers }, 'Провайдер сохранён', () => setProvider(null))
        }} />
      <CommandEditor state={command} config={data} prompts={prompts.data?.prompts ?? []} saving={save.isPending}
        onDirtyChange={setCommandDirty} onClose={() => setCommand(null)}
        onSave={(c, original) => {
          const commands = original ? data.commands.map((x) => (x.id === original ? c : x)) : [...data.commands, c]
          write({ commands }, 'Команда сохранена', () => setCommand(null))
        }} />
      <KeyModal provider={keyFor} status={keyFor ? data.keys[keyFor.id] : undefined} onClose={() => setKeyFor(null)} />
    </Stack>
  )
}

const EMPTY_PROVIDER: LlmProvider = { id: '', name: '', protocol: 'openai', base_url: '', api_key_env: '', pdf_input: false, params: {}, models: [] }

function ProviderModal({ state, onClose, onSave, saving, existing, known, onDirtyChange }: {
  state: { editing: LlmProvider | null } | null
  onClose: () => void
  onSave: (p: LlmProvider, original: string | null) => void
  saving: boolean
  existing: LlmProvider[]
  known: LlmConfig['known_params']
  onDirtyChange?: (dirty: boolean) => void
}) {
  const [p, setP] = useState<LlmProvider>(EMPTY_PROVIDER)
  useEffect(() => {
    if (state) setP(state.editing ?? EMPTY_PROVIDER)
  }, [state])
  const original = state?.editing?.id ?? null
  const taken = !original && existing.some((x) => x.id === p.id)
  const set = (patch: Partial<LlmProvider>) => setP({ ...p, ...patch })
  const dirty = !!state && JSON.stringify(p) !== JSON.stringify(state.editing ?? EMPTY_PROVIDER)
  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])
  const close = useDiscardGuard(dirty, onClose, { text: 'Изменения провайдера не сохранены.' })
  const setModelIds = (ids: string[]) => {
    const unique = [...new Set(ids.map((id) => id.trim()).filter(Boolean))]
    set({
      models: unique.map((id) => p.models.find((m) => m.id === id) ?? { id, name: '', pdf_input: null, context: null, reasoning: null }),
    })
  }
  const clean = (): LlmProvider => ({
    ...p,
    id: p.id.trim(),
    base_url: p.base_url?.trim() || null,
    api_key_env: p.api_key_env?.trim() || null,
    models: p.models.map((m) => ({ ...m, id: m.id.trim() })).filter((m) => m.id),
  })
  return (
    <Modal opened={!!state} onClose={close} title={original ? `Провайдер ${original}` : 'Новый провайдер'} size="lg">
      <Stack gap="sm">
        <Group grow>
          <TextInput size="xs" label="id" required disabled={!!original} value={p.id} onChange={(e) => set({ id: e.currentTarget.value })} error={taken ? 'такой id уже есть' : undefined} />
          <TextInput size="xs" label="Название" value={p.name} onChange={(e) => set({ name: e.currentTarget.value })} />
        </Group>
        <Select size="xs" label="Протокол" allowDeselect={false} value={p.protocol} onChange={(v) => v && set({ protocol: v as LlmProvider['protocol'] })}
          data={[{ value: 'openai', label: 'openai — Chat Completions (OpenAI-совместимый)' }, { value: 'anthropic', label: 'anthropic — Messages API' }]} />
        <TextInput size="xs" label="base_url" required={p.protocol === 'openai'} placeholder={p.protocol === 'anthropic' ? 'https://api.anthropic.com' : 'https://api.example.com/v1'}
          value={p.base_url ?? ''} onChange={(e) => set({ base_url: e.currentTarget.value })} />
        <TextInput size="xs" label="Переменная окружения с ключом" description="запасной источник, если ключ не задан в настройках" placeholder="EXAMPLE_API_KEY"
          value={p.api_key_env ?? ''} onChange={(e) => set({ api_key_env: e.currentTarget.value })} />
        <Checkbox size="xs" label="Принимает PDF файлом" description="иначе текст из PDF извлекается локально" checked={p.pdf_input} onChange={(e) => set({ pdf_input: e.currentTarget.checked })} />
        <ParamsEditor value={p.params} onChange={(params) => set({ params })} known={known[p.protocol] ?? []}
          label="Умолчания параметров" emptyText="Нет — параметры команд передаются как есть." />
        <TagsInput size="xs" label="Модели" value={p.models.map((m) => m.id)} onChange={setModelIds}
          description="id моделей; пусто — модель вводится строкой без проверки" placeholder="например, gpt-6-luna" />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <Button loading={saving} disabled={!p.id.trim() || taken || (p.protocol === 'openai' && !p.base_url?.trim())} onClick={() => onSave(clean(), original)}>Сохранить</Button>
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
