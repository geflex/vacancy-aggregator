import { Button, Group, Modal, Stack, Text, TextInput } from '@mantine/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useCreateCvDocument, useCvSnapshots, useCvVariants } from '../../api/hooks'
import type { CvDocumentOut, CvSnapshotOut, CvVariantOut } from '../../api/types'
import { SubmitButton } from '../SubmitButton'
import { buildGenericCvId, CvSelect, hasPlatform, parseGenericCvId, type GenericCvId } from './CvSelect'
import { ExternalCvsBadge } from './ExternalCvsBadge'

export type DocumentSource = { origin: 'variant' | 'snapshot'; id: number; name: string }

type FormProps = {
  /** Fixed source; none — chosen in the form (variants and snapshots). */
  source?: DocumentSource | null
  /** «Резюме под вакансию» / «Поправить TeX…»: linked to it, named after it (spec 020 §3.2). */
  vacancy?: { id: number; name: string, platform?: string }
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
  const variants = (useCvVariants().data ?? []).map(
    (v) => ({genericId: buildGenericCvId({kind: "variant", id: v.id}), isOnPlatform: vacancy?.platform ? hasPlatform(v, vacancy?.platform) : 0, ...v})
  )
  const snapshots = (useCvSnapshots(!source).data ?? []).map(
    (s) => ({genericId: buildGenericCvId({kind: "snapshot", id: s.id}), isOnPlatform: vacancy?.platform ? hasPlatform(s, vacancy?.platform) : 0, ...s})
  )
  if (vacancy) {
    variants.sort((a, b) => b.isOnPlatform - a.isOnPlatform)
    snapshots.sort((a, b) => b.isOnPlatform - a.isOnPlatform)
  }
  const cvsById = new Map<GenericCvId, CvVariantOut | CvSnapshotOut>([
    ...variants.map((v) => [v.genericId, v] as const),
    ...snapshots.map((s) => [s.genericId, s] as const),
  ])
  const [chosenGeneric, setChosenGeneric] = useState<string | null>(null)
  const chosenParsed: DocumentSource | null = source ?? (() => {
    const parsed = parseGenericCvId(chosenGeneric)
    if (!parsed || !chosenGeneric) return null
    if (parsed.kind !== "snapshot" && parsed.kind !== "variant")
      throw new Error(`Invalid kind: ${parsed.kind}`)
    const item = cvsById.get(chosenGeneric)
    return item ? { origin: parsed.kind, id: item.id, name: item.name } : null
  })()

  const [name, setName] = useState(vacancy?.name ?? (source ? `${source.name} (TeX)` : ''))
  const submit = () => {
    if (!chosenParsed) return
    // Opened before the request: a window opened later is taken for a pop-up and blocked.
    const tab = newTab ? window.open('', '_blank') : null
    create.mutate(
      { origin: chosenParsed.origin, source_id: chosenParsed.id, name: name.trim() || undefined, vacancy_id: vacancy?.id ?? null },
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
        <CvSelect 
          label="Из чего" 
          placeholder="вариант или снимок" 
          value={chosenGeneric} 
          onChange={setChosenGeneric}
          data={[
            { 
              group: 'Варианты', 
              items: variants.map((v) => ({ value: v.genericId, label: v.name })) 
            },
            { 
              group: 'Снимки', 
              items: snapshots.filter(
                (s) => s.source_name?.endsWith('.tex')
              ).map(
                (s) => ({ value: s.genericId, label: `${s.name} · ${s.created_at.slice(0, 10)}` })
              ) 
            },
          ]}
          purposeOf={id => cvsById.get(id)}
          renderRightOptionSection={(o) => <ExternalCvsBadge clickable={false} cvs={cvsById.get(o.value)?.external_cvs ?? []} />}
        />
      )}
      <TextInput label="Название" data-autofocus value={name} placeholder={chosenParsed ? `${chosenParsed.name} (TeX)` : undefined}
        onChange={(e) => setName(e.currentTarget.value)} />
      <Text size="xs" c="dimmed">
        Документ получит текущий исходник LaTeX и навыки {chosenParsed?.origin === 'snapshot' ? 'снимка' : 'варианта'}. Дальше он не связан
        с профилем: правки профиля в него не попадут.
      </Text>
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={create.isPending} disabled={!chosenGeneric} onClick={submit}>Создать</SubmitButton>
      </Group>
    </Stack>
  )
}
