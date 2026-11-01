import { Badge, Tooltip } from '@mantine/core'

import type { SkillMatch } from '../api/types'
import { matchColor, matchHint } from '../lib/match'

/** The skill match (spec 011 §6.3, §6.6): the score, what is missing and where years fall short. */
export function MatchBadge({ match, tooltip = true }: { match: SkillMatch | null; tooltip?: boolean }) {
  if (!match) return null
  const badge = (
    <Badge size="sm" variant="light" color={matchColor(match.score)} style={{ flexShrink: 0 }}>навыки {match.score}%</Badge>
  )
  if (!tooltip) return badge
  return (
    <Tooltip label={matchHint(match)} multiline maw={360} style={{ whiteSpace: 'pre-line' }}>
      {badge}
    </Tooltip>
  )
}
