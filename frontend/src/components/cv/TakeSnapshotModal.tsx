import { Button, Group, Modal, Stack, Text, TextInput } from '@mantine/core'
import { modals } from '@mantine/modals'
import { notifications } from '@mantine/notifications'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { ApiError } from '../../api/client'
import { useTakeCvSnapshot } from '../../api/hooks'
import { SubmitButton } from '../SubmitButton'

type Props = {
  /** A variant or a TeX document to take a snapshot of; `null` — the dialog is closed. */
  source: { kind: 'variant' | 'document'; id: number; name: string } | null
  onClose: () => void
}

/** «Сделать снимок» without an application — e.g. to keep the resume posted on a job site
 * (spec 016 §3.2). A manual snapshot is never removed automatically. */
export function TakeSnapshotModal({ source, onClose }: Props) {
  return (
    <Modal opened={source !== null} onClose={onClose} title={source ? `Снимок «${source.name}»` : ''}>
      {source && <TakeSnapshotForm source={source} onClose={onClose} />}
    </Modal>
  )
}

function TakeSnapshotForm({ source, onClose }: { source: NonNullable<Props['source']>; onClose: () => void }) {
  const navigate = useNavigate()
  const take = useTakeCvSnapshot()
  const [name, setName] = useState(source.name)
  const submit = (allowSingle = false) =>
    take.mutate(
      { kind: source.kind, id: source.id, name: name.trim(), allow_single_language: allowSingle },
      {
        onSuccess: ({ snapshot, existing }) => {
          if (existing) {
            notifications.show({
              title: 'Такой снимок уже есть',
              message: `«${snapshot.name}» — теперь он не удалится автоматически`,
            })
          }
          onClose()
          navigate(`/cv/snapshots/${snapshot.id}`)
        },
        // The second language did not build: ask before making a one-language snapshot (033 §4).
        onError: (error) => {
          if (allowSingle || !(error instanceof ApiError) || error.code !== 'alt-unavailable') return
          modals.openConfirmModal({
            title: 'Вторая версия резюме не собралась',
            children: <Text size="sm">{error.message}</Text>,
            labels: { confirm: 'Создать только на основном', cancel: 'Отмена' },
            onConfirm: () => submit(true),
          })
        },
      },
    )
  return (
    <Stack gap="sm">
      <Text size="sm" c="dimmed">
        Неизменяемая копия резюме в библиотеке — например, чтобы зафиксировать версию, размещённую
        на площадке. Ручной снимок не удаляется автоматически.
      </Text>
      <TextInput label="Название" data-autofocus value={name} placeholder={source.name}
        onChange={(e) => setName(e.currentTarget.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') submit() }}
        description="Если снимок с тем же содержимым уже есть, новый не создаётся" />
      {take.error && <Text size="sm" c="red">{take.error.message}</Text>}
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={take.isPending} onClick={() => submit()}>Сделать снимок</SubmitButton>
      </Group>
    </Stack>
  )
}
