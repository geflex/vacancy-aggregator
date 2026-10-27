import { Checkbox } from '@mantine/core'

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
