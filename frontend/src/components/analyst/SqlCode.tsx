import { ActionIcon, Box, CopyButton, Tooltip } from '@mantine/core'
import { IconCheck, IconCopy } from '@tabler/icons-react'
import type { ReactNode } from 'react'

const KEYWORDS = new Set(
  ('select from where group by order limit offset join left right inner outer full cross on as and or not in is null ' +
    'with distinct case when then else end having desc asc ilike like between union all over partition filter ' +
    'exists any lateral coalesce count sum avg min max interval true false nulls first last within').split(' '),
)
const TOKEN = /('(?:[^']|'')*')|("(?:[^"]|"")*")|(--[^\n]*)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z_0-9]*)|([\s\S])/g

/** SQL with keywords, strings, numbers and comments coloured: enough to read a query, without a
 * full editor (spec 025 §7.1). */
function highlight(sql: string): ReactNode[] {
  const out: ReactNode[] = []
  let plain = ''
  const flush = () => {
    if (plain) out.push(plain)
    plain = ''
  }
  for (const m of sql.matchAll(TOKEN)) {
    const [text, str, , comment, num, word] = m
    const color = str ? 'var(--mantine-color-green-8)'
      : comment ? 'var(--mantine-color-dimmed)'
        : num ? 'var(--mantine-color-orange-8)'
          : word && KEYWORDS.has(word.toLowerCase()) ? 'var(--mantine-color-violet-7)' : null
    if (!color) {
      plain += text
      continue
    }
    flush()
    out.push(<span key={m.index} style={{ color, fontWeight: word ? 600 : undefined }}>{text}</span>)
  }
  flush()
  return out
}

export function SqlCode({ sql }: { sql: string }) {
  return (
    <Box pos="relative">
      <Box component="pre" fz="xs" p="xs" pr={36} m={0}
        style={{ background: 'var(--mantine-color-default-hover)', borderRadius: 'var(--mantine-radius-sm)', whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontFamily: 'var(--mantine-font-family-monospace)' }}>
        {highlight(sql)}
      </Box>
      <CopyButton value={sql}>
        {({ copied, copy }) => (
          <Tooltip label={copied ? 'Скопировано' : 'Копировать SQL'}>
            <ActionIcon size="sm" variant="subtle" color={copied ? 'green' : 'gray'} onClick={copy} pos="absolute" top={4} right={4}>
              {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
            </ActionIcon>
          </Tooltip>
        )}
      </CopyButton>
    </Box>
  )
}
