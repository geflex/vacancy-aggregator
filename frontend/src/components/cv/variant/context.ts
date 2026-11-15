import type { CvCompany, CvDirection, CvOverrides, CvProfileDocument, CvVariantDetail } from '../../../api/types'

export type Ctx = {
  variant: CvVariantDetail
  /** The profile of the variant's direction (spec 031 §4.1) — what the variant is built on. */
  profile: CvProfileDocument
  /** The profile itself, without the direction applied. */
  baseProfile: CvProfileDocument
  /** The variant's direction; undefined — the profile has none. */
  direction: CvDirection | undefined
  effective: CvOverrides
  /** The variant's own value at the path (undefined — inherited). */
  own: (path: string[]) => unknown
  inheritedAt: (path: string[]) => unknown
  set: (path: string[], value: unknown) => void
  /** Several paths in one request. */
  setMany: (entries: [string[], unknown][]) => void
  /** Any change of the own overrides, on top of the latest (even unsaved) ones. */
  change: (fn: (own: CvOverrides) => CvOverrides) => void
  /** «Только правки» is on (spec 009 §10). */
  onlyEdits: boolean
  /** Whether to show what is at the path: always, or with «Только правки» — if the variant has own
   * overrides there (or had them when the switch was turned on: a reset one stays in place). */
  shows: (path: string[]) => boolean
}

/** Shown if any of the paths is. */
export const showsAny = (ctx: Ctx, ...paths: string[][]) => paths.some((p) => ctx.shows(p))

/** In / out of the resume over the automatic choice: a click flips it; back to auto — no override. */
/** Including an element in the variant: orange when set by hand, «auto» otherwise. */
export function useInclude(ctx: Ctx, path: string[], element: string) {
  const state = ctx.variant.resolution.elements[element] ?? { included: true, auto: true }
  const manual = state.included !== state.auto
  const flip = () => {
    const next = !state.included
    ctx.set([...path, 'include'], next === state.auto && ctx.inheritedAt([...path, 'include']) === undefined ? undefined : next)
  }
  return { included: state.included, manual, flip }
}

export function companiesInOrder(ctx: Ctx): CvCompany[] {
  const order = ctx.effective.company_order ?? []
  const byId = new Map(ctx.profile.companies.map((c) => [c.id, c]))
  const first = order.map((id) => byId.get(id)).filter((c): c is CvCompany => !!c)
  const rest = ctx.profile.companies.filter((c) => !first.includes(c)).sort((a, b) => b.start.localeCompare(a.start))
  return [...first, ...rest]
}

/** What the variant changed in a company and its errors — for its collapsed row. */
export function companyState(ctx: Ctx, c: CvCompany) {
  const ref = `companies.${c.id}`
  const override = ctx.effective.companies?.[c.id] ?? {}
  return {
    override,
    errors: ctx.variant.resolution.issues.filter((i) => i.severity === 'error' && (i.ref === ref || i.ref.startsWith(`${ref}.`))),
    // Besides including it and the page break.
    changed: Object.keys(override).some((k) => !['include', 'page_break'].includes(k)),
    included: (ctx.variant.resolution.elements[ref] ?? { included: true }).included,
  }
}

/** A {skill: bool} override as a list: what is on in the effective value. */
export const onKeys = (map: Record<string, boolean> | undefined) => Object.entries(map ?? {}).filter(([, on]) => on).map(([k]) => k)
