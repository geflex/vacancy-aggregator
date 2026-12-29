import { Button, Group, Modal, Stack, Text, TextInput } from '@mantine/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useCopyCvVariant, useCreateCvVariantChild, useCvVariants } from '../../api/hooks'
import type { CvVariantOut } from '../../api/types'
import { SubmitButton } from '../SubmitButton'
import { buildGenericCvId, CvSelect, hasPlatform, parseGenericCvId, PROFILE, type GenericCvId } from './CvSelect'
import { ExternalCvsBadge } from './ExternalCvsBadge'

type Props = {
  /** The variant to copy; `null` — chosen in the dialog (from a vacancy, spec 016 §7). */
  source: { id: number; name: string } | null
  opened: boolean
  onClose: () => void
  vacancy?: { id: number; name: string, platform: string }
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

function variantGenericId(id: number) : GenericCvId { return buildGenericCvId({kind: "variant", id}) }

export function CopyVariantForm({ source: sourceVariant, onClose, vacancy, child: isChild = false }: Omit<Props, 'opened'>) {
  const variants = (useCvVariants().data ?? []).map(
    (v) => ({genericId: variantGenericId(v.id), isOnPlatform: vacancy ? hasPlatform(v, vacancy?.platform) : 0, ...v})
  )
  if (vacancy) variants.sort((a, b) => b.isOnPlatform - a.isOnPlatform)
  const navigate = useNavigate()
  const copy = useCopyCvVariant()
  const createChild = useCreateCvVariantChild()
  const [baseGeneric, setBaseGeneric] = useState<GenericCvId | null>(sourceVariant ? variantGenericId(sourceVariant.id) : null)
  const original: CvVariantOut | undefined = variants.find((v) => v.genericId === baseGeneric)
  const [name, setName] = useState(isChild && sourceVariant ? `${sourceVariant.name} — наследник` : vacancy?.name ?? (sourceVariant ? `${sourceVariant.name} (копия)` : ''))
  // `null` — the same parent as the copied variant.
  const [parentGeneric, setParentGeneric] = useState<GenericCvId | null>(null)
  const parentValue = parentGeneric ?? (original?.parent_id ? variantGenericId(original.parent_id) : PROFILE)
  const onSuccess = (v: { id: number }) => { onClose(); navigate(`/cv/${v.id}`) }
  const submit = () => {
    if (!baseGeneric) return
    const baseRawId = parseGenericCvId(baseGeneric)?.id
    if (!baseRawId) throw Error(`cannot parse id from '${baseGeneric}'`)
    if (isChild) {
      createChild.mutate(
        { id: baseRawId, name: name.trim() || undefined, vacancy_id: vacancy?.id ?? null },
        { onSuccess },
      )
      return
    }
    const parentParsedId = parseGenericCvId(parentGeneric)
    copy.mutate(
      {
        id: baseRawId,
        name: name.trim() || undefined,
        parent_id: (
          parentParsedId === null ? undefined : 
          parentParsedId.kind === "profile" ? null : 
          parentParsedId.id
        ),
        vacancy_id: vacancy?.id ?? null,
      },
      { onSuccess },
    )
  }

  const variantsById = new Map(variants.map((v) => [v.genericId, v]))

  const error = isChild ? createChild.error : copy.error
  return (
    <Stack gap="sm">
      {!sourceVariant && (
        <CvSelect 
          label="Что копировать" 
          required
          value={baseGeneric}
          onChange={setBaseGeneric}
          data={variants.map((v) => ({ value: v.genericId, label: v.name }))}
          purposeOf={id => variantsById.get(id)}
          renderRightOptionSection={(o) => <ExternalCvsBadge clickable={false} cvs={variantsById.get(o.value)?.external_cvs ?? []} />}
        />
      )}
      <TextInput label="Название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)}
        placeholder={!isChild && original ? `${original.name} (копия)` : undefined} />
      {isChild ? (
        <Text size="sm" c="dimmed">
          Наследник получит правки варианта и будет хранить только свои отличия.
        </Text>
      ) : (
        <CvSelect 
          label="Основа" 
          value={parentValue}
          onChange={(v) => setParentGeneric(v ?? PROFILE)}
          data={[
            { value: PROFILE, label: 'Профиль (без родителя)' },
            ...variants.filter((v) => v.genericId !== baseGeneric).map((v) => ({ value: v.genericId, label: v.name })),
          ]}
          description="Копия получает те же правки, что и исходный вариант; наследники не копируются" 
          purposeOf={id => variantsById.get(id)}
          renderRightOptionSection={(o) => <ExternalCvsBadge clickable={false} cvs={variantsById.get(o.value)?.external_cvs ?? []} />}
        />
      )}
      {error && <Text size="sm" c="red">{error.message}</Text>}
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={isChild ? createChild.isPending : copy.isPending} disabled={!baseGeneric} onClick={submit}>
          {isChild ? 'Создать наследника' : 'Копировать'}
        </SubmitButton>
      </Group>
    </Stack>
  )
}
