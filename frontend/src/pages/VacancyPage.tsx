import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Center,
  Grid,
  Group,
  Loader,
  Progress,
  Slider,
  Stack,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import {
  IconArrowBackUp,
  IconExternalLink,
  IconEye,
  IconEyeOff,
  IconLink,
  IconLinkOff,
  IconPencil,
  IconStar,
  IconStarFilled,
  IconTrash,
} from '@tabler/icons-react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { api } from '../api/client'
import { keys, useFields, useInvalidateVacancies, useSettings, useSimilar, useVacancy } from '../api/hooks'
import type { VacancyDetail } from '../api/types'
import { MetadataTable } from '../components/MetadataTable'
import { MetaBadges } from '../components/VacancyCard'
import { formatDate, formatSalary } from '../lib/format'

function useVacancyMutation(id: number) {
  const qc = useQueryClient()
  const invalidate = useInvalidateVacancies()
  return useMutation({
    mutationFn: ({ path, method, json }: { path: string; method: string; json?: unknown }) =>
      api<VacancyDetail>(path, { method, json }),
    onSuccess: (data) => {
      // Group actions may return another member's card: only cache our own.
      if (data?.id === id) qc.setQueryData(keys.vacancy(id), data)
      invalidate()
    },
  })
}

function TitleEditor({ vacancy, onSave, onReset }: { vacancy: VacancyDetail; onSave: (t: string) => void; onReset: () => void }) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(vacancy.title)
  const overridden = 'title' in vacancy.manual_metadata
  if (editing) {
    return (
      <Group gap="xs">
        <TextInput flex={1} value={title} onChange={(e) => setTitle(e.currentTarget.value)} autoFocus
          onKeyDown={(e) => e.key === 'Enter' && title.trim() && (onSave(title), setEditing(false))} />
        <Button size="xs" disabled={!title.trim()} onClick={() => (onSave(title), setEditing(false))}>Сохранить</Button>
        <Button size="xs" variant="subtle" onClick={() => setEditing(false)}>Отмена</Button>
      </Group>
    )
  }
  return (
    <Group gap="xs" wrap="nowrap" align="start">
      <Title order={3}>{vacancy.title}</Title>
      <Tooltip label="Изменить заголовок"><ActionIcon variant="subtle" onClick={() => (setTitle(vacancy.title), setEditing(true))}><IconPencil size={16} /></ActionIcon></Tooltip>
      {overridden && (
        <Tooltip label={`Вернуть заголовок с площадки: «${vacancy.platform_title}»`}>
          <ActionIcon variant="subtle" color="orange" onClick={onReset}><IconArrowBackUp size={16} /></ActionIcon>
        </Tooltip>
      )}
    </Group>
  )
}

function SimilarBlock({ vacancy, onLink }: { vacancy: VacancyDetail; onLink: (otherId: number) => void }) {
  const settings = useSettings()
  const defaultThreshold = settings.data?.effective.dedup?.similarity_threshold ?? 0.6
  const [threshold, setThreshold] = useState<number | undefined>(undefined)
  const similar = useSimilar(vacancy.id, threshold)
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Title order={5}>Похожие вакансии</Title>
        <Group gap="xs" w={240}>
          <Text size="xs" c="dimmed">порог</Text>
          <Slider flex={1} min={0.1} max={1} step={0.05} size="sm" value={threshold ?? defaultThreshold}
            onChangeEnd={setThreshold} label={(v) => `${Math.round(v * 100)}%`} />
        </Group>
      </Group>
      {similar.isPending && <Loader size="sm" />}
      {similar.data?.length === 0 && <Text size="sm" c="dimmed">Нет вакансий выше порога</Text>}
      <Stack gap="xs">
        {similar.data?.map(({ vacancy: v, similarity }) => (
          <Group key={v.id} wrap="nowrap" justify="space-between">
            <Stack gap={0} style={{ minWidth: 0 }}>
              <Anchor component={Link} to={`/vacancies/${v.id}`} size="sm" lineClamp={1}>{v.title}</Anchor>
              <Text size="xs" c="dimmed" lineClamp={1}>
                {v.source_name}
                {v.metadata.company ? ` · ${v.metadata.company}` : ''}
                {formatSalary(v.metadata) ? ` · ${formatSalary(v.metadata)}` : ''}
                {v.group_size > 1 ? ` · в группе из ${v.group_size}` : ''}
              </Text>
            </Stack>
            <Group gap="xs" wrap="nowrap">
              <Tooltip label="Похожесть текста">
                <Stack gap={2} w={70}>
                  <Text size="xs" ta="right">{Math.round(similarity * 100)}%</Text>
                  <Progress size="xs" value={similarity * 100} color={similarity > 0.8 ? 'red' : 'indigo'} />
                </Stack>
              </Tooltip>
              <Button size="xs" variant="light" leftSection={<IconLink size={14} />} onClick={() => onLink(v.id)}>
                Слинковать
              </Button>
            </Group>
          </Group>
        ))}
      </Stack>
    </Card>
  )
}

function GroupBlock({ vacancy, onUnlink, onCanonical }: {
  vacancy: VacancyDetail
  onUnlink: (id: number) => void
  onCanonical: (id: number) => void
}) {
  if (!vacancy.group.length) return null
  return (
    <Card withBorder>
      <Title order={5} mb="xs">Слинкованные дубли ({vacancy.group.length})</Title>
      <Stack gap="xs">
        {vacancy.group.map((m) => (
          <Group key={m.id} justify="space-between" wrap="nowrap">
            <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
              <Tooltip label={m.is_canonical ? 'Основная — показывается в общей ленте' : 'Сделать основной'}>
                <ActionIcon variant="subtle" color="yellow" onClick={() => !m.is_canonical && onCanonical(m.id)}>
                  {m.is_canonical ? <IconStarFilled size={16} /> : <IconStar size={16} />}
                </ActionIcon>
              </Tooltip>
              <Stack gap={0} style={{ minWidth: 0 }}>
                {m.id === vacancy.id ? (
                  <Text size="sm" fw={600} lineClamp={1}>{m.title} (эта)</Text>
                ) : (
                  <Anchor component={Link} to={`/vacancies/${m.id}`} size="sm" lineClamp={1}>{m.title}</Anchor>
                )}
                <Text size="xs" c="dimmed">{m.source_name} · {formatDate(m.published_at)}</Text>
              </Stack>
            </Group>
            <Tooltip label="Отлинковать из группы">
              <ActionIcon variant="subtle" color="gray" onClick={() => onUnlink(m.id)}><IconLinkOff size={16} /></ActionIcon>
            </Tooltip>
          </Group>
        ))}
      </Stack>
    </Card>
  )
}

export function VacancyPage() {
  const id = Number(useParams().id)
  const navigate = useNavigate()
  const vacancy = useVacancy(id)
  const fields = useFields()
  const mutate = useVacancyMutation(id)
  const invalidate = useInvalidateVacancies()
  const remove = useMutation({
    mutationFn: () => api<void>(`/vacancies/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      notifications.show({ message: 'Вакансия удалена и добавлена в список исключённых' })
      invalidate()
      navigate(-1)
    },
  })

  if (vacancy.isPending) return <Center py="xl"><Loader /></Center>
  if (vacancy.isError) return <Alert color="red">{vacancy.error.message}</Alert>
  const v = vacancy.data
  const salary = formatSalary(v.metadata)

  const setField = (name: string, value: unknown) =>
    mutate.mutateAsync({ path: `/vacancies/${id}/metadata`, method: 'PATCH', json: { set: { [name]: value } } })
  const resetField = (name: string) =>
    mutate.mutateAsync({ path: `/vacancies/${id}/metadata`, method: 'PATCH', json: { reset: [name] } })
  const groupAction = (path: string, method: string, json?: unknown) => mutate.mutate({ path, method, json })

  const confirmDelete = () =>
    modals.openConfirmModal({
      title: 'Удалить вакансию?',
      children: (
        <Text size="sm">
          Вакансия будет удалена вместе с ручными правками и добавлена в список исключённых, чтобы не собраться снова.
          Вернуть её можно, убрав из списка исключённых в настройках (тогда она соберётся заново, если ещё есть на
          площадке).
        </Text>
      ),
      labels: { confirm: 'Удалить', cancel: 'Отмена' },
      confirmProps: { color: 'red' },
      onConfirm: () => remove.mutate(),
    })

  return (
    <Grid maw={1400} gap="lg">
      <Grid.Col span={{ base: 12, lg: 7 }}>
        <Stack gap="sm">
          <TitleEditor vacancy={v} onSave={(t) => setField('title', t)} onReset={() => resetField('title')} />
          <Group gap="xs">
            {v.metadata.company ? <Text fw={600}>{String(v.metadata.company)}</Text> : null}
            {salary && <Text c="green.7" fw={600}>{salary}</Text>}
            <MetaBadges md={v.metadata} />
            {v.is_archived && <Badge color="gray">архив</Badge>}
            {v.hidden && <Badge color="gray">скрыта</Badge>}
          </Group>
          <Group gap="md">
            <Text size="sm" c="dimmed">{v.source_name} · опубликовано {formatDate(v.published_at)} · найдено {formatDate(v.first_seen_at)}</Text>
            {v.url && (
              <Anchor href={v.url} target="_blank" rel="noopener noreferrer" size="sm">
                <Group gap={4}>Открыть оригинал <IconExternalLink size={14} /></Group>
              </Anchor>
            )}
          </Group>
          <Group gap="xs">
            <Button size="xs" variant="default" leftSection={v.hidden ? <IconEye size={14} /> : <IconEyeOff size={14} />}
              onClick={() => mutate.mutate({ path: `/vacancies/${id}`, method: 'PATCH', json: { hidden: !v.hidden } })}>
              {v.hidden ? 'Показать в лентах' : 'Скрыть'}
            </Button>
            <Button size="xs" variant="subtle" color="red" leftSection={<IconTrash size={14} />} onClick={confirmDelete} loading={remove.isPending}>
              Удалить
            </Button>
          </Group>
          <Card withBorder>
            {v.description_html ? (
              <div className="description" dangerouslySetInnerHTML={{ __html: v.description_html }} />
            ) : (
              <Text className="description plain-text" size="sm">{v.description_text || 'Описание недоступно'}</Text>
            )}
          </Card>
        </Stack>
      </Grid.Col>
      <Grid.Col span={{ base: 12, lg: 5 }}>
        <Stack gap="md">
          <GroupBlock
            vacancy={v}
            onUnlink={(memberId) => groupAction(`/vacancies/${memberId}/group`, 'DELETE')}
            onCanonical={(memberId) => groupAction(`/groups/${v.group_id}/canonical`, 'POST', { other_id: memberId })}
          />
          <SimilarBlock vacancy={v} onLink={(otherId) => groupAction(`/vacancies/${id}/links`, 'POST', { other_id: otherId })} />
          <Card withBorder>
            <Title order={5} mb="xs">Метаданные</Title>
            {fields.data && (
              <MetadataTable vacancy={v} fields={fields.data} saving={mutate.isPending} onSet={setField} onReset={resetField} />
            )}
          </Card>
        </Stack>
      </Grid.Col>
    </Grid>
  )
}
