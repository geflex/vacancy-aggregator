import { Anchor, Button, Divider, Group, Loader, Modal, Select, Stack, Text, Textarea, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { notifications } from '@mantine/notifications'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router'

import { api } from '../api/client'
import { useCreateVacancy, useInvalidateVacancies } from '../api/hooks'
import type { ByLinkResult, LinkCheck, RunOut } from '../api/types'
import { PLATFORM_LABELS } from '../lib/format'
import { useDiscardGuard } from '../lib/unsaved'
import { ManualSourceSelect } from './ManualSourceSelect'
import { SubmitButton } from './SubmitButton'

const EMPTY = { source_id: '', title: '', url: '', company: '', description: '' }
const POLL_MS = 2000

function linkLabel(check: LinkCheck): string {
  if (check.platform === 'telegram') return `пост Telegram ${check.chat ?? ''}`.trim()
  return PLATFORM_LABELS[check.platform ?? ''] ?? check.platform ?? ''
}

/** "Новая вакансия": by a link the worker loads (spec 023), or by hand (spec 060). */
export function CreateVacancyModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const [form, setForm] = useState(EMPTY)
  const [link, setLink] = useState('')
  const [settingsSource, setSettingsSource] = useState<string | null>(null)
  const [loading, setLoading] = useState<{ runId: number; label: string } | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const create = useCreateVacancy()
  const invalidate = useInvalidateVacancies()
  const navigate = useNavigate()
  const set = (key: keyof typeof EMPTY) => (e: { currentTarget: { value: string } }) =>
    setForm({ ...form, [key]: e.currentTarget.value })
  const dirty = link !== '' || JSON.stringify(form) !== JSON.stringify(EMPTY)
  const resetAndClose = () => {
    create.reset()
    setForm(EMPTY)
    setLink('')
    setLoadError(null)
    onClose()
  }
  const close = useDiscardGuard(dirty, resetAndClose, { text: 'Данные новой вакансии не сохранены.' })

  const [debounced] = useDebouncedValue(link.trim(), 400)
  const check = useQuery({
    queryKey: ['link-check', debounced],
    queryFn: () => api<LinkCheck>(`/vacancies/by-link/check?url=${encodeURIComponent(debounced)}`),
    enabled: debounced !== '',
  })
  const checked = check.data && debounced === link.trim() ? check.data : null
  const sources = checked?.sources ?? []

  const open = (id: number) => {
    resetAndClose()
    navigate(`/vacancies/${id}`)
  }

  const load = useMutation({
    mutationFn: () =>
      api<ByLinkResult>('/vacancies/by-link', {
        method: 'POST',
        json: { url: link.trim(), settings_source: sources.length > 1 ? settingsSource ?? sources[0].id : null },
      }),
    onSuccess: (result) => {
      setLoadError(null)
      if (result.existing !== null) open(result.existing)
      else if (result.run) setLoading({ runId: result.run.id, label: checked ? linkLabel(checked) : 'площадки' })
    },
    onError: (e) => setLoadError(e.message),
  })

  // Polled here, not in the dialog's content: loading goes on when the dialog is closed (§6).
  const run = useQuery({
    queryKey: ['run', loading?.runId],
    queryFn: () => api<RunOut>(`/runs/${loading?.runId}`),
    enabled: loading !== null,
    refetchInterval: (q) => (q.state.data && !['queued', 'running'].includes(q.state.data.status) ? false : POLL_MS),
  })
  const done = run.data && loading && run.data.id === loading.runId && !['queued', 'running'].includes(run.data.status)
    ? run.data
    : null
  useEffect(() => {
    if (!done) return
    setLoading(null) // eslint-disable-line react-hooks/set-state-in-effect -- the run is over
    void invalidate()
    const id = done.vacancy_id
    if (done.status === 'failed' || id === null) {
      if (opened) setLoadError(done.error ?? 'Не удалось загрузить вакансию')
      else notifications.show({ color: 'red', title: 'Не удалось добавить вакансию', message: done.error ?? '' })
      return
    }
    if (opened) {
      if (done.error) notifications.show({ color: 'yellow', message: done.error })
      open(id)
      return
    }
    setLink('')
    notifications.show({
      color: done.status === 'partial' ? 'yellow' : undefined,
      title: done.created ? 'Вакансия добавлена' : 'Эта вакансия уже есть',
      message: (
        <Stack gap={4}>
          {done.error && <Text size="sm">{done.error}</Text>}
          <Anchor size="sm" onClick={() => navigate(`/vacancies/${id}`)}>Открыть</Anchor>
        </Stack>
      ),
    })
  }, [done]) // eslint-disable-line react-hooks/exhaustive-deps -- once per finished run

  const submit = () =>
    create.mutate(
      {
        source_id: form.source_id,
        title: form.title.trim(),
        url: form.url.trim() || null,
        description_text: form.description.trim() || null,
        metadata: form.company.trim() ? { company: form.company.trim() } : {},
      },
      { onSuccess: (v) => open(v.id) },
    )

  const recognized = checked?.platform != null && checked.existing === null
  let hint: ReactNode = 'hh.ru, Хабр Карьера, Talanto, Hirify, RVC, GeekJob, getmatch, HireHi, telegra.ph или пост t.me/…'
  if (link.trim() && !checked) hint = 'Проверяем ссылку…'
  else if (checked?.error) hint = <Text span c="red" size="xs">{checked.error}</Text>
  else if (checked && checked.platform === null)
    hint = (
      <>
        Ссылка не распознана —{' '}
        <Anchor size="xs" onClick={() => setForm({ ...form, url: form.url || link.trim() })}>заполните вручную</Anchor>
      </>
    )
  else if (checked && checked.existing !== null)
    hint = (
      <>
        Эта вакансия уже есть — <Anchor size="xs" onClick={() => open(checked.existing!)}>открыть</Anchor>
      </>
    )
  else if (checked) hint = `Загрузим: ${linkLabel(checked)}`

  return (
    <Modal opened={opened} onClose={close} title="Новая вакансия" size="lg">
      <Stack gap="sm">
        <TextInput
            label="Ссылка на вакансию"
            placeholder="https://…"
            description={hint}
            value={link}
            onChange={(e) => {
              setLink(e.currentTarget.value)
              setLoadError(null)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && recognized && !loading) load.mutate()
            }}
            disabled={loading !== null}
            inputWrapperOrder={['label', 'input', 'description', 'error']}
            data-autofocus
          />
        {sources.length > 1 && (
          <Select
            label="Настройки загрузки"
            description="Источник, с настройками которого открыть страницу"
            data={sources.map((s) => ({ value: s.id, label: s.name }))}
            value={settingsSource && sources.some((s) => s.id === settingsSource) ? settingsSource : sources[0].id}
            onChange={setSettingsSource}
            allowDeselect={false}
            disabled={loading !== null}
          />
        )}
        {loadError && <Text size="sm" c="red">{loadError}</Text>}
        <Group justify="flex-end">
          {loading ? (
            <Group gap="xs">
              <Loader size="xs" />
              <Text size="sm" c="dimmed">Загружаем: {loading.label}… Окно можно закрыть.</Text>
            </Group>
          ) : (
            <Button disabled={!recognized} loading={load.isPending} onClick={() => load.mutate()}>
              {loadError ? 'Повторить' : 'Загрузить'}
            </Button>
          )}
        </Group>

        <Divider label="или заполните вручную" labelPosition="center" />
        {create.error && <Text c="red" size="sm">{create.error.message}</Text>}
        <ManualSourceSelect value={form.source_id} onChange={(source_id) => setForm({ ...form, source_id })} />
        <TextInput label="Заголовок" required value={form.title} onChange={set('title')} />
        <TextInput label="Ссылка" placeholder="https://…" value={form.url} onChange={set('url')} />
        <TextInput label="Компания" value={form.company} onChange={set('company')} />
        <Textarea label="Описание" autosize minRows={6} maxRows={20} value={form.description} onChange={set('description')} />
        <Text size="xs" c="dimmed">
          Контакты, зарплата, формат и другие поля извлекутся из описания автоматически; остальное можно заполнить в
          карточке после создания.
        </Text>
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton disabled={!form.title.trim() || !form.source_id} loading={create.isPending} onClick={submit}>Создать</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}
