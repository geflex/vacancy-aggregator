import { IconAddressBook, IconBrandGithub, IconBrandLinkedin, IconBrandTelegram, IconMail, IconPhone, IconWorld } from '@tabler/icons-react'

import type { CvContactKind } from '../../api/types'

const ICONS = {
  telegram: IconBrandTelegram,
  email: IconMail,
  phone: IconPhone,
  linkedin: IconBrandLinkedin,
  github: IconBrandGithub,
  site: IconWorld,
  other: IconAddressBook,
} satisfies Record<CvContactKind, unknown>

/** A contact type's icon: «geflex» of LinkedIn and of GitHub tell apart (spec 009 §4.2, B69). */
export function ContactIcon({ kind, size = 14 }: { kind: CvContactKind; size?: number }) {
  const Icon = ICONS[kind] ?? IconAddressBook
  return <Icon size={size} stroke={1.6} style={{ flexShrink: 0, verticalAlign: 'middle' }} />
}
