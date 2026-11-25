import { Text } from '@mantine/core'
import { modals } from '@mantine/modals'
import { useCallback, useEffect, useRef } from 'react'
import { useBlocker, type BlockerFunction } from 'react-router'

/**
 * Unsaved input is never lost silently (spec 001 §8.0): leaving a page asks «Уйти без
 * сохранения?», closing a dialog with fields — «Закрыть без сохранения?». The form itself knows
 * whether it is dirty; the page and the dialog just route their close through these helpers.
 */

const LEAVE_TEXT = 'Несохранённые изменения пропадут.'
const CLOSE_TEXT = 'Несохранённые изменения в форме пропадут.'

function ask({ title, text, confirm, cancel, onConfirm, onCancel }: {
  title: string
  text: string
  confirm: string
  cancel: string
  onConfirm: () => void
  onCancel?: () => void
}) {
  modals.openConfirmModal({
    title,
    children: <Text size="sm">{text}</Text>,
    labels: { confirm, cancel },
    confirmProps: { color: 'red' },
    onConfirm,
    onCancel,
  })
}

/** The browser's own warning on reload or tab close. */
export function useBeforeUnload(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])
}

/**
 * Leaves the page only after a confirmation while `dirty`. `shouldBlock` narrows it: the resume
 * profile, for one, keeps its draft across its own tabs, so moving inside it is not leaving.
 */
export function useLeaveGuard(dirty: boolean, { text = LEAVE_TEXT, shouldBlock }: {
  text?: string
  shouldBlock?: BlockerFunction
} = {}) {
  useBeforeUnload(dirty)
  const blocker = useBlocker((args) => {
    if (!dirty) return false
    if (shouldBlock) return shouldBlock(args)
    return args.currentLocation.pathname !== args.nextLocation.pathname
  })
  // One dialog per blocked navigation, not one per rerender while it waits for the answer.
  const asked = useRef(false)
  useEffect(() => {
    if (blocker.state !== 'blocked') {
      asked.current = false
      return
    }
    if (asked.current) return
    asked.current = true
    ask({
      title: 'Уйти без сохранения?',
      text,
      confirm: 'Уйти',
      cancel: 'Остаться',
      onConfirm: () => {
        asked.current = false
        blocker.proceed()
      },
      onCancel: () => {
        asked.current = false
        blocker.reset()
      },
    })
  }, [blocker, text])
}

/**
 * A guarded `onClose` for a dialog with fields: a click outside, Esc, the cross and «Отмена» all
 * ask first while the draft differs from what was opened.
 */
export function useDiscardGuard(dirty: boolean, onClose: () => void, { text = CLOSE_TEXT }: { text?: string } = {}) {
  useBeforeUnload(dirty)
  return useCallback(() => {
    if (!dirty) {
      onClose()
      return
    }
    ask({
      title: 'Закрыть без сохранения?',
      text,
      confirm: 'Закрыть',
      cancel: 'Продолжить',
      onConfirm: onClose,
    })
  }, [dirty, onClose, text])
}
