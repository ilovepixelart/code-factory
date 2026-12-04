import { STAGES, type Board, type Card } from './board'

// TanStack Query structurally shares unchanged fields between consecutive HTTP snapshots.
function sameExcept<T extends object>(before: T, after: T, field: keyof T): boolean {
  return (
    Object.keys(before).length === Object.keys(after).length &&
    (Object.keys(before) as (keyof T)[]).every((key) => key === field || before[key] === after[key])
  )
}

// A detail page uses other cards for its link picker and relationship summaries.
function changesRelatedDetail(before: Card, after: Card): boolean {
  return (
    before.id !== after.id ||
    before.repository !== after.repository ||
    before.title !== after.title ||
    before.stage !== after.stage ||
    before.parent !== after.parent ||
    before.archived !== after.archived ||
    before.links !== after.links
  )
}

function refreshesCard(
  old: Card | undefined,
  card: Card,
  repository: string,
  id: string,
  streamReady: boolean,
): boolean {
  if (!old) return true
  if (old === card) return false
  const own = card.repository === repository && card.id === id
  if (streamReady && !own) return changesRelatedDetail(old, card)
  return (!streamReady && own) || !sameExcept(old, card, 'open_questions')
}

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
      next.some((card, index) => refreshesCard(previous[index], card, repository, id, streamReady))
    )
  })
}
