import { Button, Group, Stack, Text } from '@mantine/core'
import { modals } from '@mantine/modals'
import { useState } from 'react'

import { DeleteHint, DontExclude } from '../DontExclude'

export function ConfirmActions({
  text,
  danger,
  onConfirm,
}: {
  text: string
  danger: boolean
  onConfirm: (exclude: boolean) => void
}) {
  const [keep, setKeep] = useState(false)
  return (
    <Stack gap="sm">
      <Text size="sm">{text}</Text>
      {danger && (
        <>
          <Text size="sm" c="red">
            Удаление нельзя отменить. Вакансии попадут в список исключённых и не будут собраны повторно.
          </Text>
          <DeleteHint />
          <DontExclude onChange={setKeep} />
        </>
      )}
      <Group justify="flex-end" mt="sm">
        <Button variant="default" onClick={() => modals.closeAll()}>
          Отмена
        </Button>
        <Button
          color={danger ? 'red' : undefined}
          onClick={() => {
            modals.closeAll()
            onConfirm(!keep)
          }}
        >
          Применить
        </Button>
      </Group>
    </Stack>
  )
}
