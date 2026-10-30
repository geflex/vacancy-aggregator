import { ActionIcon, Tooltip } from '@mantine/core'
import { IconCheck, IconX } from '@tabler/icons-react'
import { useEffect, useEffectEvent } from 'react'

import { dialogOpen } from '../lib/dialogs'
import type { Span } from '../lib/textmap'
import type { PickHandler } from './Picker'
import { usePicker } from './Picker'

/** Ctrl+Enter saves, Esc cancels — also with the focus in the description (spec 008 §2). */
export function useEditorKeys(save: () => void, cancel: () => void) {
  const onKey = useEffectEvent((e: KeyboardEvent) => {
    // A dialog over the card («Добавить в реестр») has its own keys (spec 001 §8).
    if (dialogOpen()) return
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault()
      save()
    } else if (e.key === 'Escape' && !e.defaultPrevented) {
      // An open dropdown closes first.
      if ((e.target as Element | null)?.closest?.('[aria-expanded="true"]')) return
      cancel()
    }
  })
  useEffect(() => {
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}

export function EditorButtons({ onSave, onCancel }: { onSave: () => void; onCancel: () => void }) {
  return (
    <>
      <Tooltip label="Сохранить (Ctrl+Enter)"><ActionIcon color="green" variant="light" onClick={onSave}><IconCheck size={14} /></ActionIcon></Tooltip>
      <Tooltip label="Отмена (Esc)"><ActionIcon color="gray" variant="subtle" onClick={onCancel}><IconX size={14} /></ActionIcon></Tooltip>
    </>
  )
}

/**
 * While mounted in the card: the editor picks from the description, its draft is highlighted
 * and it is the property being edited (undo is off).
 */
export function usePickMode(name: string, onPick: PickHandler, draft: Span[]) {
  const picker = usePicker()
  const handler = useEffectEvent(onPick)
  const setHandler = picker?.setHandler
  const setEditing = picker?.setEditing
  const setLayer = picker?.setLayer
  useEffect(() => {
    if (!setHandler || !setEditing) return
    setHandler((pick) => handler(pick))
    setEditing(name)
    return () => {
      setHandler(null)
      setEditing(null)
    }
  }, [setHandler, setEditing, name])
  const key = JSON.stringify(draft)
  useEffect(() => {
    setLayer?.('draft', JSON.parse(key))
  }, [setLayer, key])
  useEffect(() => () => setLayer?.('draft', []), [setLayer])
}
