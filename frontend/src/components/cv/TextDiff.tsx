import { Stack, Text } from '@mantine/core'
import { useMemo } from 'react'

import { type Segment, inlineDiff } from '../../lib/linediff'

function Segments({ segments, side }: { segments: Segment[]; side: 'removed' | 'added' }) {
  return (
    <>
      {segments.map((segment, i) =>
        segment.changed ? (
          <span key={i} className={side === 'removed' ? 'text-diff-removed' : 'text-diff-added'}>
            {segment.text}
          </span>
        ) : (
          <span key={i}>{segment.text}</span>
        ),
      )}
    </>
  )
}

/** A changed field by words: the old side struck and tinted where it differs, the new one tinted
 * (spec 032 §3.2). For one field's value — the whole resume is `AlignedDiff`. */
export function InlineTextDiff({ before, after }: { before: string; after: string }) {
  const diff = useMemo(() => inlineDiff(before, after), [before, after])
  return (
    <Stack gap={0}>
      <Text size="xs" component="div" style={{ whiteSpace: 'pre-wrap' }}>
        <Segments segments={diff.left} side="removed" />
      </Text>
      <Text size="xs" component="div" style={{ whiteSpace: 'pre-wrap' }}>
        <Segments segments={diff.right} side="added" />
      </Text>
    </Stack>
  )
}
