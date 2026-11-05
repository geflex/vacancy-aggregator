import type { CvContactKind } from '../api/types'

/** Contact types of the profile (spec 009 §3.1). */
export const CONTACT_KINDS: { value: CvContactKind; label: string }[] = [
  { value: 'telegram', label: 'Telegram' },
  { value: 'email', label: 'Email' },
  { value: 'phone', label: 'Телефон' },
  { value: 'linkedin', label: 'LinkedIn' },
  { value: 'github', label: 'GitHub' },
  { value: 'site', label: 'Сайт' },
  { value: 'other', label: 'Другое' },
]

export const contactKindLabel = (kind: CvContactKind) => CONTACT_KINDS.find((k) => k.value === kind)?.label ?? kind
