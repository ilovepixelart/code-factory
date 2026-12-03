import { STAGES, type Board } from './board'

// TanStack Query structurally shares unchanged fields between consecutive HTTP snapshots.
function sameExcept<T extends object>(before: T, after: T, field: keyof T): boolean {
  return (
    Object.keys(before).length === Object.keys(after).length &&
    (Object.keys(before) as (keyof T)[]).every((key) => key === field || before[key] === after[key])
  )
}

/** Preserve the broad fallback unless every change is another ticket's question count. */
export function boardRefreshesTicket(
  before: Board | null | undefined,
  after: Board | null | undefined,
  repository: string,
  id: string,
  streamReady = false,
): boolean {
  if (!before || !after || !sameExcept(before, after, 'columns')) return true
  return STAGES.some((stage) => {
    const previous = before.columns[stage]
    const next = after.columns[stage]
    if (previous === next) return false
    return (
      previous.length !== next.length ||
      next.some((card, index) => {
        const old = previous[index]
        if (old === card) return false
        return (
          !old ||
          (!streamReady && card.repository === repository && card.id === id) ||
          !sameExcept(old, card, 'open_questions')
        )
      })
    )
  })
}
