import { Badge, Tooltip } from '@mantine/core'

import type { SkillMatch } from '../api/types'
import { matchColor, matchHint } from '../lib/match'

/**
 * The skill match (spec 011 §6.3, §6.6): the score, what is missing and where years fall short.
 * `compact` — the feed card: just the percent on a filled badge, like «новая» (spec 001 §8.0).
 */
export function MatchBadge({ match, tooltip = true, compact = false }: { match: SkillMatch | null; tooltip?: boolean; compact?: boolean }) {
  if (!match) return null
  const badge = compact
    ? <Badge size="xs" variant="filled" color={matchColor(match.score)} style={{ flexShrink: 0 }}>{match.score}%</Badge>
    : <Badge size="sm" variant="light" color={matchColor(match.score)} style={{ flexShrink: 0 }}>навыки {match.score}%</Badge>
  if (!tooltip) return badge
  return (
    <Tooltip label={matchHint(match)} multiline maw={360} style={{ whiteSpace: 'pre-line' }}>
      {badge}
    </Tooltip>
  )
}
