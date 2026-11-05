import { type MantineColorScheme, SegmentedControl, Stack, Text, useMantineColorScheme } from '@mantine/core'

const SCHEMES: { value: MantineColorScheme; label: string }[] = [
  { value: 'light', label: 'Светлая' },
  { value: 'dark', label: 'Тёмная' },
  { value: 'auto', label: 'Как в системе' },
]

/**
 * «Интерфейс» (spec 001 §8.5): the colour scheme of this browser. Applied at once, no «Сохранить»;
 * Mantine keeps the choice in localStorage, «Как в системе» follows the OS setting live.
 */
export function InterfaceTab() {
  const { colorScheme, setColorScheme } = useMantineColorScheme()
  return (
    <Stack gap={6} maw={480}>
      <Text size="sm" fw={500}>Тема</Text>
      <SegmentedControl
        value={colorScheme}
        onChange={(v) => setColorScheme(v as MantineColorScheme)}
        data={SCHEMES}
      />
      <Text size="xs" c="dimmed">Применяется сразу и запоминается в этом браузере.</Text>
    </Stack>
  )
}
