import { Collapse, Group, Text, UnstyledButton } from '@mantine/core'
import { IconChevronDown, IconChevronRight } from '@tabler/icons-react'
import { useState } from 'react'

import { AlignedDiff } from '../../AlignedDiff'

/** The resume's TXT output in two columns, like VS Code's diff (spec 032 §3.2); folded by default. */
export function ResumeTextDiff({ left, right, onlyDiff, defaultOpen = false }: {
  left: string
  right: string
  onlyDiff: boolean
  /** Unfolded from the start (the tailoring screen shows the comparison as its main content). */
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <>
      <UnstyledButton onClick={() => setOpen((o) => !o)}>
        <Group gap={4}>
          {open ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
          <Text size="sm" c="dimmed">Текст резюме: было → стало</Text>
        </Group>
      </UnstyledButton>
      <Collapse expanded={open}>
        <AlignedDiff left={left} right={right} onlyDiff={onlyDiff} />
      </Collapse>
    </>
  )
}