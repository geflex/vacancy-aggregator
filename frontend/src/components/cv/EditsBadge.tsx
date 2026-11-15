import { Badge, Tooltip } from '@mantine/core'

/** «правок: N» with the summary by section in the hint (spec 009 §4.5, §10); none without edits. */
export function EditsBadge({ count, summary, size = 'sm' }: { count: number; summary: string[]; size?: 'xs' | 'sm' }) {
  if (!count) return null
  return (
    <Tooltip multiline maw={420} label={summary.map((line) => <div key={line}>{line}</div>)}>
      <Badge size={size} variant="light" color="orange" style={{ flexShrink: 0 }}>правок: {count}</Badge>
    </Tooltip>
  )
}
