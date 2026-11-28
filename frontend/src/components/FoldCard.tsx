import { Box, Card, Collapse, Group, Text, UnstyledButton } from '@mantine/core'
import { IconChevronDown, IconChevronRight } from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'

/** A card that folds to its title (spec 015 §5.2, 053 §3.5). */
export function FoldCard({
  title,
  defaultOpened = false,
  children,
}: {
  title: string
  defaultOpened?: boolean
  children: ReactNode
}) {
  const [opened, setOpened] = useState(defaultOpened)
  return (
    <Card withBorder p="sm">
      <UnstyledButton w="100%" onClick={() => setOpened((o) => !o)}>
        <Group gap={6} wrap="nowrap">
          {opened ? <IconChevronDown size={16} /> : <IconChevronRight size={16} />}
          <Text size="sm" fw={500}>
            {title}
          </Text>
        </Group>
      </UnstyledButton>
      <Collapse expanded={opened}>
        <Box mt="xs">{children}</Box>
      </Collapse>
    </Card>
  )
}
