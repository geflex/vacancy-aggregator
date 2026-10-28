import { createContext } from 'react'

/** The place in the app header where a page puts its title (spec 001 §8). */
export const HeaderSlot = createContext<HTMLElement | null>(null)
