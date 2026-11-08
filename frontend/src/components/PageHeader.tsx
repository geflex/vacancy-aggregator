import { Title } from '@mantine/core'
import { type ReactNode, use, useEffect } from 'react'
import { createPortal } from 'react-dom'

import { HeaderSlot } from '../lib/headerSlot'

const APP_NAME = 'Агрегатор вакансий'

/**
 * The page title, shown in the app header and in the browser tab (spec 001 §8).
 * A string becomes an h4, the size of the app name; anything else goes as is and then needs `title` for the tab.
 */
export function PageHeader({ children, title }: { children: ReactNode; title?: string }) {
  const slot = use(HeaderSlot)
  const tabTitle = title ?? (typeof children === 'string' ? children : undefined)
  useEffect(() => {
    document.title = tabTitle ? `${tabTitle} — ${APP_NAME}` : APP_NAME
    return () => {
      document.title = APP_NAME
    }
  }, [tabTitle])
  if (!slot) return null
  return createPortal(typeof children === 'string' ? <Title order={4} lineClamp={1}>{children}</Title> : children, slot)
}
