import { Button, Group, Modal, SegmentedControl, Stack, TextInput } from '@mantine/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useCreateCvVariant, useCvVariants } from '../../api/hooks'
import type { CvLang } from '../../api/types'
import { LANGS } from '../../lib/cv'
import { SubmitButton } from '../SubmitButton'
import { CopyVariantForm } from './CopyVariantModal'
import { CreateDocumentForm } from './CreateDocumentModal'
import { ExternalCvsBadge } from './ExternalCvsBadge'
import { buildGenericCvId, CvSelect, hasPlatform, parseGenericCvId } from './CvSelect'

const LAST_PARENT = 'cv-last-parent'
const PROFILE = 'profile'

type Props = {
  opened: boolean
  onClose: () => void
  /** «Резюме под вакансию» (spec 009 §4.3): linked to it, named after it. */
  vacancy?: { id: number; name: string; platform: string }
}

/** A new variant: a child of another variant or of the profile; for a vacancy — also a copy
 * of a variant (spec 016 §7) or a TeX document from a variant or a snapshot (spec 020 §3.2). */
export function CreateVariantModal({ opened, onClose, vacancy }: Props) {
  const [mode, setMode] = useState<'child' | 'copy' | 'tex'>('child')
  return (
    <Modal opened={opened} onClose={onClose} title={vacancy ? 'Резюме под вакансию' : 'Новый вариант резюме'}>
      {opened && vacancy && (
        <SegmentedControl fullWidth mb="sm" value={mode} onChange={(v) => setMode(v as 'child' | 'copy' | 'tex')}
          data={[{ value: 'child', label: 'Наследник' }, { value: 'copy', label: 'Копия' }, { value: 'tex', label: 'TeX-документ' }]} />
      )}
      {opened && (vacancy && mode === 'copy'
        ? <CopyVariantForm source={null} onClose={onClose} vacancy={vacancy} />
        : vacancy && mode === 'tex'
          ? <CreateDocumentForm onClose={onClose} vacancy={vacancy} />
          : <CreateVariantForm onClose={onClose} vacancy={vacancy} />)}
    </Modal>
  )
}

function CreateVariantForm({ onClose, vacancy }: Omit<Props, 'opened'>) {
  const variants = (useCvVariants().data ?? []).map(
    (v) => ({genericId: buildGenericCvId({kind: "variant", id: v.id}), isOnPlatform: vacancy ? hasPlatform(v, vacancy.platform) : 0, ...v})
  )
  if (vacancy) variants.sort((a, b) => b.isOnPlatform - a.isOnPlatform)
  const variantsById = new Map(variants.map((item) => [item.genericId, item] as const))

  const navigate = useNavigate()
  const create = useCreateCvVariant()
  const [name, setName] = useState(vacancy?.name ?? '')
  const [parentGeneric, setParentGeneric] = useState<string>(() => {
    if (!vacancy) return PROFILE
    try {
      return localStorage.getItem(LAST_PARENT) ?? PROFILE
    } catch {
      return PROFILE
    }
  })
  const [lang, setLang] = useState<CvLang>('ru')
  const parentParsed = parseGenericCvId(parentGeneric)
  if (!parentParsed) throw Error(`invalid id: '${parentGeneric}'`)
  const parentId = parentParsed.kind === "profile" ? null : parentParsed.id
  const submit = () => {
    try {
      localStorage.setItem(LAST_PARENT, parentGeneric)
    } catch {
      /* private mode */
    }
    create.mutate(
      {
        name: name.trim(),
        parent_id: parentId,
        vacancy_id: vacancy?.id ?? null,
        // A child inherits the language; a root variant sets it.
        overrides: parentId === null ? { lang } : {},
      },
      { onSuccess: (v) => { onClose(); navigate(`/cv/${v.id}`) } },
    )
  }
  return (
    <Stack gap="sm">
      <TextInput label="Название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)} />
      <CvSelect 
        label="Основа" 
        value={parentGeneric}
        onChange={(v) => setParentGeneric(v ?? PROFILE)}
        data={[
          { value: PROFILE, label: 'Профиль (без родителя)' },
          ...variants.map((v) => ({ value: v.genericId, label: v.name })),
        ]}
        description="Вариант хранит только отличия от основы; правки основы видны в нём" 
        purposeOf={id => variantsById.get(id)}
        renderRightOptionSection={(o) => <ExternalCvsBadge clickable={false} cvs={variantsById.get(o.value)?.external_cvs ?? []} />}
      />
      {parentId === null && (
        <SegmentedControl data={LANGS} value={lang} onChange={(v) => setLang(v as CvLang)} />
      )}
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={create.isPending} disabled={!name.trim()} onClick={submit}>Создать</SubmitButton>
      </Group>
    </Stack>
  )
}
