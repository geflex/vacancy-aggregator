import { Button, Group, Modal, SegmentedControl, Select, Stack, TextInput } from '@mantine/core'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useCreateCvVariant, useCvProfile, useCvVariants } from '../../api/hooks'
import type { CvLang, CvLevel } from '../../api/types'
import { LANGS, LEVELS } from '../../lib/cv'
import { directionsOf } from '../../lib/cvDirections'
import { skillKey } from '../../lib/skills'
import { SubmitButton } from '../SubmitButton'
import { CopyVariantForm } from './CopyVariantModal'
import { CreateDocumentForm } from './CreateDocumentModal'

const LAST_PARENT = 'cv-last-parent'
const PROFILE = 'profile'

type Props = {
  opened: boolean
  onClose: () => void
  /** «Резюме под вакансию» (spec 009 §4.3): linked to it, named after it; `specializations` —
   * its position's, in order: the direction is picked by them (spec 031 §4.3). */
  vacancy?: { id: number; name: string; specializations?: string[] }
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
  const variants = useCvVariants().data ?? []
  const navigate = useNavigate()
  const create = useCreateCvVariant()
  const [name, setName] = useState(vacancy?.name ?? '')
  const [parent, setParent] = useState<string>(() => {
    if (!vacancy) return PROFILE
    try {
      return localStorage.getItem(LAST_PARENT) ?? PROFILE
    } catch {
      return PROFILE
    }
  })
  const [lang, setLang] = useState<CvLang>('ru')
  const [level, setLevel] = useState<CvLevel>('senior')
  const parentId = parent === PROFILE ? null : Number(parent)
  // The direction (spec 031 §4.3): by the vacancy's specializations, else the parent's.
  const profileDoc = useCvProfile().data?.document
  const directions = profileDoc ? directionsOf(profileDoc) : []
  const bySpecialization = (name: string | null | undefined) =>
    directions.find((d) => !!name && skillKey(d.specialization) === skillKey(name))
  const parentDirection = parentId === null ? directions[0] : bySpecialization(variants.find((v) => v.id === parentId)?.direction)
  const fromVacancy = (vacancy?.specializations ?? []).map(bySpecialization).find((d) => !!d)
  const suggested = fromVacancy ?? parentDirection
  const [picked, setPicked] = useState<string | null>(null)
  const direction = picked ?? suggested?.id ?? null
  const submit = () => {
    try {
      localStorage.setItem(LAST_PARENT, parent)
    } catch {
      /* private mode */
    }
    create.mutate(
      {
        name: name.trim(),
        parent_id: parentId,
        vacancy_id: vacancy?.id ?? null,
        // A child inherits language and level; a root variant sets them. The direction — only if
        // it differs from the parent's (spec 031 §4.3).
        overrides: {
          ...(parentId === null ? { lang, level } : {}),
          ...(direction && direction !== parentDirection?.id ? { direction } : {}),
        },
      },
      { onSuccess: (v) => { onClose(); navigate(`/cv/${v.id}`) } },
    )
  }
  return (
    <Stack gap="sm">
      <TextInput label="Название" data-autofocus value={name} onChange={(e) => setName(e.currentTarget.value)} />
      <Select label="Основа" value={parent} onChange={(v) => setParent(v ?? PROFILE)} allowDeselect={false}
        data={[{ value: PROFILE, label: 'Профиль (без родителя)' }, ...variants.map((v) => ({ value: String(v.id), label: v.name }))]}
        description="Вариант хранит только отличия от основы; правки основы видны в нём" />
      {parentId === null && (
        <Group grow>
          <SegmentedControl data={LANGS} value={lang} onChange={(v) => setLang(v as CvLang)} />
          <SegmentedControl data={LEVELS} value={level} onChange={(v) => setLevel(v as CvLevel)} />
        </Group>
      )}
      {directions.length > 1 && (
        <Select label="Направление" allowDeselect={false} value={direction}
          data={directions.map((d, i) => ({ value: d.id, label: i === 0 ? `${d.specialization} (основное)` : d.specialization }))}
          onChange={(v) => setPicked(v)}
          description={picked ? undefined : fromVacancy
            ? `По специализации вакансии: ${fromVacancy.specialization}`
            : vacancy ? 'У вакансии нет специализации с направлением — как у основы' : 'Как у основы'} />
      )}
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onClose}>Отмена</Button>
        <SubmitButton loading={create.isPending} disabled={!name.trim()} onClick={submit}>Создать</SubmitButton>
      </Group>
    </Stack>
  )
}
