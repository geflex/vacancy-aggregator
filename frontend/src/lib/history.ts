/** Undo and redo of a vacancy's property edits (spec 008 §6): per browser tab, lost on reload. */
import { useSyncExternalStore } from 'react'

/** A field's override: its value, or none (the platform's value is effective). */
export type FieldState = { manual: true; value: unknown } | { manual: false }

/** States of the edited fields: the salary is one step of several fields (spec 008 §2.1). */
export type FieldStates = Record<string, FieldState>

export interface Step {
  before: FieldStates
  after: FieldStates
}

interface Stacks {
  undo: Step[]
  redo: Step[]
}

const LIMIT = 100
const EMPTY: Stacks = { undo: [], redo: [] }
const stacks = new Map<number, Stacks>()
const listeners = new Set<() => void>()

function update(id: number, next: Stacks) {
  stacks.set(id, next)
  listeners.forEach((l) => l())
}

export function fieldState(manual: Record<string, unknown>, field: string): FieldState {
  return field in manual ? { manual: true, value: manual[field] } : { manual: false }
}

/** A new edit clears redo. */
export function record(id: number, step: Step) {
  const { undo } = stacks.get(id) ?? EMPTY
  update(id, { undo: [...undo, step].slice(-LIMIT), redo: [] })
}

/** Take the step to undo (moved to redo); the caller applies `step.before`. */
export function takeUndo(id: number): Step | null {
  const { undo, redo } = stacks.get(id) ?? EMPTY
  const step = undo.at(-1)
  if (!step) return null
  update(id, { undo: undo.slice(0, -1), redo: [...redo, step] })
  return step
}

/** Take the step to redo (moved back to undo); the caller applies `step.after`. */
export function takeRedo(id: number): Step | null {
  const { undo, redo } = stacks.get(id) ?? EMPTY
  const step = redo.at(-1)
  if (!step) return null
  update(id, { undo: [...undo, step], redo: redo.slice(0, -1) })
  return step
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

export function useHistory(id: number): Stacks {
  return useSyncExternalStore(subscribe, () => stacks.get(id) ?? EMPTY)
}
