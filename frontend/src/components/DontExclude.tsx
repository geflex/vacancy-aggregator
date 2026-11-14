import { Checkbox, Text } from '@mantine/core'

/** "Не исключать" in delete dialogs (spec §5.4): delete without an exclusion record. */
export function DontExclude({ onChange }: { onChange: (keep: boolean) => void }) {
  return (
    <Checkbox
      label="Не исключать"
      description="Не добавлять в исключённые: вакансия соберётся снова, если ещё есть на площадке"
      onChange={(e) => onChange(e.currentTarget.checked)}
    />
  )
}

/** Deletion is for junk; a vacancy that doesn't fit is hidden (spec 029 §7). */
export function DeleteHint() {
  return (
    <Text size="xs" c="dimmed">
      Удаление — для мусора: реклама, пустые посты, не вакансии, сильно устаревшее. Не подошла по условиям — лучше
      скрыть: вакансия вернётся, если работодатель их изменит.
    </Text>
  )
}
