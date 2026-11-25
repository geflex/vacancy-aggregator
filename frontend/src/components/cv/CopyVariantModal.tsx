import { Button, Group, Modal, Select, Stack, Text, TextInput } from '@mantine/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useCopyCvVariant, useCreateCvVariantChild, useCvVariants } from '../../api/hooks'
import type { CvVariantOut } from '../../api/types'
import { SubmitButton } from '../SubmitButton'

const PROFILE = 'profile'

type Props = {
  /** The variant to copy; `null` — chosen in the dialog (from a vacancy, spec 016 §7). */
  source: { id: number; name: string } | null
  opened: boolean
  onClose: () => void
  vacancy?: { id: number; name: string }
  /** «Создать наследника»: the parent is the source variant, no own overrides (spec 016 §7). */
  child?: boolean
}

/** «Копировать»: a new variant with the same overrides, by default with the same parent
 * (spec 016 §7). With `child` — «Создать наследника» of the source variant. */
export function CopyVariantModal({ source, opened, onClose, vacancy, child = false }: Props) {
  const title = source
    ? child ? `Наследник «${source.name}»` : `Копировать «${source.name}»`
    : 'Копия варианта'
  return (
    <Modal opened={opened} onClose={onClose} title={title}>
      {opened && <CopyVariantForm source={source} onClose={onClose} vacancy={vacancy} child={child} />}
    </Modal>
  )
}

export function CopyVariantForm({ source, onClose, vacancy, child = false }: Omit<Props, 'opened'>) {
  const variants = useCvVariants().data ?? []
  const navigate = useNavigate()
  const copy = useCopyCvVariant()
  const createChild = useCreateCvVariantChild()
  const [chosen, setChosen] = useState<string | null>(source ? String(source.id) : null)
  const original: CvVariantOut | undefined = variants.find((v) => String(v.id) === chosen)
  const [name, setName] = useState(child && source ? `${source.name} — наследник` : vacancy?.name ?? (source ? `${source.name} (копия)` : ''))
  // `undefined` — the same parent as the copied variant.
  const [parent, setParent] = useState<string | undefined>(undefined)
  const parentValue = parent ?? (original?.parent_id ? String(original.parent_id) : PROFILE)
  const onSuccess = (v: { id: number }) => { onClose(); navigate(`/cv/${v.id}`) }
  const submit = () => {
    if (!chosen) return
    if (child) {
      createChild.mutate(
        { id: Number(chosen), name: name.trim() || undefined, vacancy_id: vacancy?.id ?? null },
        { onSuccess },
      )
      return
    }
    copy.mutate(
      {
        id: Number(chosen),
        name: name.trim() || undefined,
        ...(parent !== undefined ? { parent_id: parent === PROFILE ? null : Number(parent) } : {}),
        vacancy_id: vacancy?.id ?? null,
      },
      { onSuccess },
    )
  }
  const error = child ? createChild.error : copy.error
  return (
    <Stack gap="sm">
      {!source && (
        <Select label="Что копировать" searchable required value={chosen} allowDeselect={false}
          data={variants.map((v) => ({ value: String(v.id), label: v.name }))} onChange={setChosen} />
      )}
      <TextInput label="Название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)}
        placeholder={!child && original ? `${original.name} (копия)` : undefined} />
      {child ? (
        <Text size="sm" c="dimmed">
          Наследник получит правки варианта и будет хранить только свои отличия.
        </Text>
      ) : (
        <Select label="Основа" value={parentValue} allowDeselect={false} onChange={(v) => setParent(v ?? PROFILE)}
          data={[
            { value: PROFILE, label: 'Профиль (без родителя)' },
            ...variants.filter((v) => String(v.id) !== chosen).map((v) => ({ value: String(v.id), label: v.name })),
          ]}
          description="Копия получает те же правки, что и исходный вариант; наследники не копируются" />
      )}
      {error && <Text size="sm" c="red">{error.message}</Text>}
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={child ? createChild.isPending : copy.isPending} disabled={!chosen} onClick={submit}>
          {child ? 'Создать наследника' : 'Копировать'}
        </SubmitButton>
      </Group>
    </Stack>
  )
}
