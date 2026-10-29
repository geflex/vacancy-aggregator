import { Box } from '@mantine/core'
import { useViewportSize } from '@mantine/hooks'
import { type ReactNode, useState } from 'react'

/**
 * Columns that scroll on their own, filling the window below their top (wide screens only;
 * the breakpoint and column widths are in the CSS class: `sources-split`, `vacancy-split`).
 */
export function SplitView({ className, children }: { className: string; children: ReactNode }) {
  const [top, setTop] = useState(0)
  useViewportSize() // re-measure on resize
  const measure = (el: HTMLDivElement | null) => {
    if (el) setTop(el.getBoundingClientRect().top + window.scrollY)
  }
  return (
    <Box ref={measure} className={className}
      style={{ '--split-height': `calc(100dvh - ${top}px - var(--mantine-spacing-md))` }}>
      {children}
    </Box>
  )
}
