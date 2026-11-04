import { Button, Group, Modal, Select, Stack, Text, TextInput } from '@mantine/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useCreateCvDocument, useCvSnapshots, useCvVariants } from '../../api/hooks'
import type { CvDocumentOut } from '../../api/types'
import { SubmitButton } from '../SubmitButton'

export type DocumentSource = { origin: 'variant' | 'snapshot'; id: number; name: string }

type FormProps = {
  /** Fixed source; none — chosen in the form (variants and snapshots). */
  source?: DocumentSource | null
  /** «Резюме под вакансию» / «Поправить TeX…»: linked to it, named after it (spec 020 §3.2). */
  vacancy?: { id: number; name: string }
  /** Open the editor in a new tab: the application dialog stays (spec 020 §6). */
  newTab?: boolean
  onClose: () => void
  onCreated?: (document: CvDocumentOut) => void
}

/** «Править как TeX»: a TeX document from a variant's or a snapshot's `.tex` (spec 020 §3). */
export function CreateDocumentModal({ opened, ...props }: FormProps & { opened: boolean }) {
  return (
    <Modal opened={opened} onClose={props.onClose} title={props.source ? `Править как TeX: ${props.source.name}` : 'TeX-документ'}>
      {opened && <CreateDocumentForm {...props} />}
    </Modal>
  )
}

export function CreateDocumentForm({ source, vacancy, newTab = false, onClose, onCreated }: FormProps) {
  const navigate = useNavigate()
  const create = useCreateCvDocument()
  const variants = useCvVariants().data ?? []
  const snapshots = useCvSnapshots(!source).data ?? []
  const [picked, setPicked] = useState<string | null>(null)
  const chosen: DocumentSource | null = source ?? (() => {
    if (!picked) return null
    const [origin, id] = picked.split(':')
    const list = origin === 'variant' ? variants : snapshots
    const item = list.find((x) => x.id === Number(id))
    return item ? { origin: origin as DocumentSource['origin'], id: item.id, name: item.name } : null
  })()
  const [name, setName] = useState(vacancy?.name ?? (source ? `${source.name} (TeX)` : ''))
  const submit = () => {
    if (!chosen) return
    // Opened before the request: a window opened later is taken for a pop-up and blocked.
    const tab = newTab ? window.open('', '_blank') : null
    create.mutate(
      { origin: chosen.origin, source_id: chosen.id, name: name.trim() || undefined, vacancy_id: vacancy?.id ?? null },
      {
        onSuccess: (made) => {
          onCreated?.(made)
          onClose()
          if (tab) tab.location.href = `/cv/documents/${made.id}`
          else navigate(`/cv/documents/${made.id}`)
        },
        onError: () => tab?.close(),
      },
    )
  }
  return (
    <Stack gap="sm">
      {!source && (
        <Select label="Из чего" placeholder="вариант или снимок" searchable value={picked} onChange={setPicked}
          data={[
            { group: 'Варианты', items: variants.map((v) => ({ value: `variant:${v.id}`, label: v.name })) },
            { group: 'Снимки', items: snapshots.filter((s) => s.source_name?.endsWith('.tex')).map((s) => ({ value: `snapshot:${s.id}`, label: `${s.name} · ${s.created_at.slice(0, 10)}` })) },
          ]} />
      )}
      <TextInput label="Название" data-autofocus value={name} placeholder={chosen ? `${chosen.name} (TeX)` : undefined}
        onChange={(e) => setName(e.currentTarget.value)} />
      <Text size="xs" c="dimmed">
        Документ получит текущий исходник LaTeX и навыки {chosen?.origin === 'snapshot' ? 'снимка' : 'варианта'}. Дальше он не связан
        с профилем: правки профиля в него не попадут.
      </Text>
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={create.isPending} disabled={!chosen} onClick={submit}>Создать</SubmitButton>
      </Group>
    </Stack>
  )
}
