import { Badge, Popover } from '@mantine/core'
import { IconNote, IconTarget } from '@tabler/icons-react'
import type { CvPurpose } from '../../api/types'
import { matchesPurpose } from '../../lib/cvPurpose'
import './purpose.css'

export function PurposeHint({ item, wanted, active, show, hide, deferHide, hold }: {
  item: CvPurpose
  wanted: Set<string>
  active: boolean
  show: () => void
  hide: () => void
  deferHide: () => void
  hold: () => void
}) {
  const names = item.specializations ?? []
  const note = item.note?.trim()
  if (!names.length && !note) return null
  const shared = matchesPurpose(item, wanted)
  const description = [names.join(', '), shared.length ? 'Общие с вакансией — ' + shared.join(', ') : '', note]
    .filter(Boolean).join('\n')
  const anchor = (
    <span className="cv-purpose" aria-label={description}
      onMouseDown={e => e.preventDefault()} onClick={e => { e.stopPropagation(); show() }}
      onMouseEnter={show} onMouseLeave={deferHide}>
      {names.length > 0 && <>
        <Badge size="sm" variant={shared.length ? 'filled' : 'outline'} tt="none" className="cv-purpose-wide">
          {shared[0] ?? names[0]}{names.length > 1 && ' +' + (names.length - 1)}
        </Badge>
        <IconTarget size={15} className="cv-purpose-small" />
      </>}
      {note && <IconNote size={16} aria-label="Заметка" />}
    </span>
  )
  if (!active) return anchor
  return (
    <Popover opened onDismiss={hide} withinPortal withArrow width="min(320px, 85vw)" zIndex={500}>
      <Popover.Target>{anchor}</Popover.Target>
      <Popover.Dropdown role="tooltip" onMouseEnter={hold} onMouseLeave={deferHide}
        onMouseDown={e => e.preventDefault()} onClick={e => e.stopPropagation()}
        style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', overflowY: 'auto', maxHeight: '35vh', fontSize: 'var(--mantine-font-size-sm)' }}>
        {description}
      </Popover.Dropdown>
    </Popover>
  )
}
