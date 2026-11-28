import { Anchor, Text } from '@mantine/core'
import { Link } from 'react-router'

import { useLlmContext } from '../../api/llmContext'
import type { LlmContextUsage } from '../../api/types'

const SENTENCE = {
  both: 'Учтены память и доп. сведения профиля',
  memory: 'Учтена память',
  extra: 'Учтены дополнительные сведения профиля',
}

/** «Учтены память и доп. сведения» above a feature's generate button (spec 053 §3.5). */
export function MemoryHint({ usage }: { usage: keyof LlmContextUsage }) {
  const doc = useLlmContext().data
  if (!doc) return null
  const memory = doc.memory_enabled && !!doc.memory.trim()
  const extra = doc.usage[usage] && !!doc.profile_extra.trim()
  if (!memory && !extra) return null
  return (
    <Text size="xs" c="dimmed">
      {memory && extra ? SENTENCE.both : memory ? SENTENCE.memory : SENTENCE.extra} ·{' '}
      <Anchor component={Link} to="/settings/memory" size="xs">
        Настройки → Память
      </Anchor>
    </Text>
  )
}
