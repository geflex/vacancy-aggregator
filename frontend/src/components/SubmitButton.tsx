import { Button, Tooltip } from '@mantine/core'
import type { ButtonProps } from '@mantine/core'
import type { ReactNode } from 'react'

/** A dialog's main action: Ctrl+Enter presses it (spec 001 §8). */
export function SubmitButton({ onClick, children, ...props }: ButtonProps & { onClick: () => void; children: ReactNode }) {
  return (
    <Tooltip label="Ctrl+Enter" openDelay={400}>
      <Button {...props} onClick={onClick} data-modal-submit>{children}</Button>
    </Tooltip>
  )
}
