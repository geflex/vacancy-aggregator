import { Title } from '@mantine/core'
import { type ReactNode, use } from 'react'
import { createPortal } from 'react-dom'

import { HeaderSlot } from '../lib/headerSlot'

/** The page title, shown in the app header. A string becomes an h3; anything else goes as is. */
export function PageHeader({ children }: { children: ReactNode }) {
  const slot = use(HeaderSlot)
  if (!slot) return null
  return createPortal(typeof children === 'string' ? <Title order={3} lineClamp={1}>{children}</Title> : children, slot)
}
