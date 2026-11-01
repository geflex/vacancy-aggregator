import { Button, Group, Modal, Select, Stack, TextInput } from '@mantine/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useCopyCvVariant, useCvVariants } from '../../api/hooks'
import type { CvVariantOut } from '../../api/types'
import { SubmitButton } from '../SubmitButton'

const PROFILE = 'profile'

type Props = {
  /** The variant to copy; `null` — chosen in the dialog (from a vacancy, spec 016 §7). */
  source: { id: number; name: string } | null
  opened: boolean
  onClose: () => void
  vacancy?: { id: number; name: string }
}

/** «Копировать»: a new variant with the same overrides, by default with the same parent
 * (spec 016 §7). */
export function CopyVariantModal({ source, opened, onClose, vacancy }: Props) {
  return (
    <Modal opened={opened} onClose={onClose} title={source ? `Копировать «${source.name}»` : 'Копия варианта'}>
      {opened && <CopyVariantForm source={source} onClose={onClose} vacancy={vacancy} />}
    </Modal>
  )
}

export function CopyVariantForm({ source, onClose, vacancy }: Omit<Props, 'opened'>) {
  const variants = useCvVariants().data ?? []
  const navigate = useNavigate()
  const copy = useCopyCvVariant()
  const [chosen, setChosen] = useState<string | null>(source ? String(source.id) : null)
  const original: CvVariantOut | undefined = variants.find((v) => String(v.id) === chosen)
  const [name, setName] = useState(vacancy?.name ?? (source ? `${source.name} (копия)` : ''))
  // `undefined` — the same parent as the copied variant.
  const [parent, setParent] = useState<string | undefined>(undefined)
  const parentValue = parent ?? (original?.parent_id ? String(original.parent_id) : PROFILE)
  const submit = () => {
    if (!chosen) return
    copy.mutate(
      {
        id: Number(chosen),
        name: name.trim() || undefined,
        ...(parent !== undefined ? { parent_id: parent === PROFILE ? null : Number(parent) } : {}),
        vacancy_id: vacancy?.id ?? null,
      },
      { onSuccess: (v) => { onClose(); navigate(`/cv/${v.id}`) } },
    )
  }
  return (
    <Stack gap="sm">
      {!source && (
        <Select label="Что копировать" searchable required value={chosen} allowDeselect={false}
          data={variants.map((v) => ({ value: String(v.id), label: v.name }))} onChange={setChosen} />
      )}
      <TextInput label="Название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)}
        placeholder={original ? `${original.name} (копия)` : undefined} />
      <Select label="Основа" value={parentValue} allowDeselect={false} onChange={(v) => setParent(v ?? PROFILE)}
        data={[
          { value: PROFILE, label: 'Профиль (без родителя)' },
          ...variants.filter((v) => String(v.id) !== chosen).map((v) => ({ value: String(v.id), label: v.name })),
        ]}
        description="Копия получает те же правки, что и исходный вариант; наследники не копируются" />
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={copy.isPending} disabled={!chosen} onClick={submit}>Копировать</SubmitButton>
      </Group>
    </Stack>
  )
}
