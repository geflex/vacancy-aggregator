import { Button, Group, Modal, Stack, Textarea } from '@mantine/core'
import { useState } from 'react'

import { useSetHidden } from '../api/hooks'
import { SubmitButton } from './SubmitButton'

type Props = { vacancy: { id: number; notes: string }; opened: boolean; onClose: () => void }

/** «Скрыть» first offers to edit the notes, e.g. why it is hidden (spec §8.1); «Показать» needs no dialog. */
export function HideModal({ vacancy, opened, onClose }: Props) {
  return (
    <Modal opened={opened} onClose={onClose} title="Скрыть вакансию" size="lg">
      {/* The content mounts on open, so the draft starts from the current notes. */}
      <HideForm vacancy={vacancy} onClose={onClose} />
    </Modal>
  )
}

function HideForm({ vacancy, onClose }: Omit<Props, 'opened'>) {
  const [draft, setDraft] = useState(vacancy.notes)
  const setHidden = useSetHidden()
  const hide = () =>
    setHidden.mutate({ id: vacancy.id, hidden: true, notes: draft !== vacancy.notes ? draft : undefined }, { onSuccess: onClose })
  return (
    <Stack gap="sm">
      <Textarea label="Заметки" description="Например, почему скрыта; можно оставить как есть" autosize minRows={4} maxRows={16}
        data-autofocus value={draft} onChange={(e) => setDraft(e.currentTarget.value)} />
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={setHidden.isPending} onClick={hide}>Скрыть</SubmitButton>
      </Group>
    </Stack>
  )
}
