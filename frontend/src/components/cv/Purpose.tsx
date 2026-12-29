import { Alert, Badge, Button, Group, Modal, MultiSelect, Stack, Text, Textarea, UnstyledButton } from '@mantine/core'
import { useDiscardGuard } from '../../lib/unsaved'
import { IconNote, IconTarget } from '@tabler/icons-react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../../api/client'
import { cvKeys, useSpecializations } from '../../api/hooks'
import type { CvLibraryKind, CvPurpose } from '../../api/types'
import './purpose.css'

type Resume = CvPurpose & { id: number; name: string }
const labels = { variant: 'Вариант', snapshot: 'Снимок', document: 'TeX-документ', file: 'Файл' }

export function PurposeModal({ item, kind, close }: { item: Resume; kind: CvLibraryKind; close: () => void }) {
  const registry = useSpecializations()
  const [values, setValues] = useState(item.specializations)
  const [note, setNote] = useState(item.note ?? '')
  const names = registry.data?.specializations.map(s => s.name) ?? []
  const missing = values.filter(v => !names.includes(v))
  const changed = values.length !== item.specializations.length || values.some((v, i) => v !== item.specializations[i])
  const discard = useDiscardGuard(changed || note !== (item.note ?? ''), close)
  const client = useQueryClient()
  const save = useMutation({
    meta: { silent: true },
    mutationFn: () => api<CvPurpose & { updated_at?: string }>(`/cv/${kind}s/${item.id}`, {
      method: 'PATCH', json: { note, ...(changed ? { specializations: values } : {}) },
    }),
    onSuccess: updated => {
      // Keep the preview version intact. Purpose edits never change the rendered resume.
      const key = cvKeys[kind](item.id)
      client.setQueryData(key, (current: typeof updated | undefined) => current && {
        ...current,
        note: updated.note,
        specializations: updated.specializations,
        ...(updated.updated_at && { updated_at: updated.updated_at }),
      }, { updatedAt: client.getQueryState(key)?.dataUpdatedAt })
      void client.invalidateQueries({ queryKey: ['cv', kind + 's'] })
      void client.invalidateQueries({ queryKey: ['cv', 'library'] })
      close()
    },
  })
  return (
    <Modal opened onClose={() => { if (!save.isPending) discard() }} title="Назначение резюме">
      <Stack>
        <Text size="sm" c="dimmed">{labels[kind]} · {item.name}</Text>
        <MultiSelect label="Специализации" searchable clearable placeholder={values.length ? undefined : 'Выберите из реестра'}
          data={[...names, ...missing.map(value => ({ value, label: registry.data ? value + ' (нет в реестре)' : value }))]}
          value={values} onChange={setValues} disabled={!registry.data || save.isPending}
          error={registry.isError ? 'Реестр недоступен. Заметку можно сохранить.' : undefined} />
        <Textarea label="Заметка" autosize minRows={3} maxRows={10} value={note} disabled={save.isPending}
          onChange={e => setNote(e.currentTarget.value)}
          description="Помогает выбрать резюме. Может передаваться модели при подборе. В резюме и письмо не попадёт." />
        {save.error && <Alert color="red">{save.error.message}</Alert>}
        <Group justify="flex-end">
          <Button variant="default" disabled={save.isPending} onClick={discard}>Отмена</Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>Сохранить</Button>
        </Group>
      </Stack>
    </Modal>
  )
}

export function PurposeButton({ kind, item, compact }: { kind: CvLibraryKind; item: Resume; compact?: boolean }) {
  const [opened, setOpened] = useState(false)
  const names = item.specializations ?? []
  const hasNote = !!item.note?.trim()
  if (compact && !names.length && !hasNote) return null
  const label = ['Назначение', ...names, hasNote && 'Есть заметка'].filter(Boolean).join(' · ')
  return (
    <>
      <UnstyledButton className="cv-purpose" aria-label={label} title={label} onClick={() => setOpened(true)}>
        {names.length || !hasNote ? <IconTarget className={names.length ? 'cv-purpose-small' : ''} size={16} /> : null}
        {names.length > 0 && <Badge size="sm" variant="light" tt="none" className="cv-purpose-wide">
          {names[0]}{names.length > 1 && ' +' + (names.length - 1)}
        </Badge>}
        {!compact && !names.length && <Text span size="sm" className="cv-purpose-wide">Назначение</Text>}
        {hasNote && <IconNote size={16} />}
      </UnstyledButton>
      {opened && <PurposeModal item={item} kind={kind} close={() => setOpened(false)} />}
    </>
  )
}
