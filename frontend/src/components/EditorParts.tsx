import { ActionIcon, Tooltip } from '@mantine/core'
import { IconCheck, IconX } from '@tabler/icons-react'
import { useCallback, useEffect, useEffectEvent, useRef } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'

import { dialogOpen } from '../lib/dialogs'
import type { Span } from '../lib/textmap'
import type { PickHandler } from './Picker'
import { usePicker } from './Picker'

/** Marks an editor's root: Enter in its fields saves (spec 008 §2). */
export const EDITOR_ROOT = { 'data-va-editor': '' }

// Enter on these keeps its own meaning; outside the editor — on any field too.
const OWN_ENTER = 'button, a, textarea'
const FIELD = `${OWN_ENTER}, input, select, [contenteditable="true"], [role="button"]`

/**
 * Enter (and Ctrl+Enter) saves, Esc cancels at once — also with a dropdown open and with the
 * focus in the description (spec 008 §2). An Enter the field takes itself (an option chosen, a
 * value added) does not save here. Returns `saveSoon` for `onOptionSubmit` of a single-value
 * field with a dropdown: an option chosen by Enter or a click saves once it has rendered.
 */
export function useEditorKeys(save: () => void, cancel: () => void) {
  const latest = useRef(save)
  useEffect(() => {
    latest.current = save
  })
  const saveSoon = useCallback(() => {
    setTimeout(() => latest.current())
  }, [])
  const onKey = useEffectEvent((e: KeyboardEvent) => {
    // A dialog over the card («Добавить в реестр») has its own keys (spec 001 §8).
    if (dialogOpen() || e.isComposing) return
    if (e.key === 'Escape') {
      e.preventDefault()
      cancel()
      return
    }
    if (e.key !== 'Enter' || e.shiftKey || e.altKey || e.defaultPrevented) return
    const target = e.target instanceof Element ? e.target : null
    if (!(e.ctrlKey || e.metaKey) && target?.closest(target.closest('[data-va-editor]') ? OWN_ENTER : FIELD)) return
    e.preventDefault()
    save()
  })
  useEffect(() => {
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return saveSoon
}

/**
 * `onKeyDownCapture` of a single-value select: Mantine's Enter on it with no option highlighted
 * (re)opens the dropdown — it saves instead (spec 008 §2). With an option highlighted the
 * select chooses it and `saveSoon` saves.
 */
export const selectEnter = (save: () => void) => (e: ReactKeyboardEvent<HTMLInputElement>) => {
  if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.currentTarget.getAttribute('aria-activedescendant')) return
  e.preventDefault()
  e.stopPropagation()
  save()
}

/**
 * A multiselect opened on entry highlights a picked option, and Mantine's Enter would click it
 * (unpick). Enter saves instead unless an option was chosen with the arrows; after choosing,
 * the next Enter saves (spec 008 §2). For `onKeyDownCapture` of a wrapper.
 */
export function useSelectEnter(save: () => void) {
  const navigated = useRef(false)
  return (e: ReactKeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') navigated.current = true
    else if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
      if (navigated.current) {
        navigated.current = false
        return
      }
      e.preventDefault()
      e.stopPropagation()
      save()
    }
  }
}

/** Focuses the field with its text selected: typing replaces the value (spec 008 §2, B52). */
export function useSelectOnMount<T extends HTMLInputElement = HTMLInputElement>() {
  const ref = useRef<T>(null)
  useEffect(() => {
    const input = ref.current
    if (!input) return
    input.focus()
    // After the number input's own caret placement on focus.
    const timer = setTimeout(() => input.select())
    return () => clearTimeout(timer)
  }, [])
  return ref
}

export function EditorButtons({ onSave, onCancel }: { onSave: () => void; onCancel: () => void }) {
  return (
    <>
      <Tooltip label="Сохранить (Enter)"><ActionIcon color="green" variant="light" onClick={onSave}><IconCheck size={14} /></ActionIcon></Tooltip>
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
