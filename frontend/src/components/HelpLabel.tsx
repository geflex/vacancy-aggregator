import { Group, Tooltip } from '@mantine/core'
import { IconHelp } from '@tabler/icons-react'
import type { ReactNode } from 'react'

/** A field or column label with a help icon explaining it in a tooltip. */
export function HelpLabel({ label, help }: { label: ReactNode; help: ReactNode }) {
  return (
    <Group component="span" display="inline-flex" gap={4} wrap="nowrap" style={{ verticalAlign: 'bottom' }}>
      <span>{label}</span>
      <Tooltip label={help} multiline w={360} withArrow>
        <IconHelp size={14} style={{ cursor: 'help', flexShrink: 0 }} />
      </Tooltip>
    </Group>
  )
}
