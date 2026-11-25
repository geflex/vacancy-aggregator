import { Button, Group, Modal, Stack, Textarea } from '@mantine/core'
import { useState } from 'react'

import { useSetHidden } from '../api/hooks'
import type { HideReason } from '../api/types'
import { useDiscardGuard } from '../lib/unsaved'
import { HideReasonsField } from './HideReasons'
import { SubmitButton } from './SubmitButton'

type Vacancy = { id: number; notes: string; hidden: boolean; hide_reasons: HideReason[] }
type Props = { vacancy: Vacancy; opened: boolean; onClose: () => void }

/** «Скрыть» asks why — the reasons (spec 029 §3.2) and the notes (spec §8.1); on a hidden position
 * the same dialog changes the reasons. «Показать» needs no dialog. */
export function HideModal({ vacancy, opened, onClose }: Props) {
  // The content mounts on open, so the draft starts from the current notes and reasons.
  if (!opened) return null
  return <HideForm vacancy={vacancy} onClose={onClose} />
}

function HideForm({ vacancy, onClose }: Omit<Props, 'opened'>) {
  const [draft, setDraft] = useState(vacancy.notes)
  const [reasons, setReasons] = useState<HideReason[]>(vacancy.hide_reasons)
  const dirty = draft !== vacancy.notes || JSON.stringify(reasons) !== JSON.stringify(vacancy.hide_reasons)
  const close = useDiscardGuard(dirty, onClose, { text: 'Причина скрытия и заметки не сохранены.' })
  const setHidden = useSetHidden()
  const save = () =>
    setHidden.mutate(
      {
        id: vacancy.id,
        hidden: vacancy.hidden ? undefined : true,
        notes: draft !== vacancy.notes ? draft : undefined,
        hide_reasons: reasons,
      },
      { onSuccess: onClose },
    )
  return (
    <Modal opened onClose={close} title={vacancy.hidden ? 'Причины скрытия' : 'Скрыть вакансию'} size="lg">
      <Stack gap="sm">
        <HideReasonsField value={reasons} onChange={setReasons} />
        <Textarea label="Заметки" description="Например, почему скрыта; можно оставить как есть" autosize minRows={4} maxRows={16}
          data-autofocus value={draft} onChange={(e) => setDraft(e.currentTarget.value)} />
        <Group justify="flex-end">
          <Button variant="subtle" onClick={close}>Отмена</Button>
          <SubmitButton loading={setHidden.isPending} onClick={save}>{vacancy.hidden ? 'Сохранить' : 'Скрыть'}</SubmitButton>
        </Group>
      </Stack>
    </Modal>
  )
}
