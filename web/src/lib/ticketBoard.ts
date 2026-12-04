import { replaceEqualDeep } from '@tanstack/vue-query'
import { STAGES, type Board, type Card } from './board'

// TanStack Query structurally shares unchanged fields between consecutive HTTP snapshots.
function sameExcept<T extends object>(before: T, after: T, field: keyof T): boolean {
  return (
    Object.keys(before).length === Object.keys(after).length &&
    (Object.keys(before) as (keyof T)[]).every((key) => key === field || before[key] === after[key])
  )
}

function connectedBoardRefreshesTicket(
  before: Board,
  after: Board,
  repository: string,
  id: string,
  linked: Readonly<Record<string, unknown>>,
): boolean {
  if (before.columns === after.columns) return false
  const relevant = (card: Card) => card.repository === repository || card.id in linked
  const relevantCards = (board: Board) =>
    STAGES.flatMap((stage) => board.columns[stage].filter(relevant))
  const previous = new Map(relevantCards(before).map((card) => [card.id, card]))
  const cards = relevantCards(after)
  if (cards.length !== previous.size) return true
  return cards.some((card) => {
    const old = previous.get(card.id)
    if (old?.repository !== card.repository) return true
    if (old === card) return false
    if (card.id === id && card.repository === repository)
      return replaceEqualDeep(old, { ...card, open_questions: old.open_questions }) !== old
    if (card.id in linked) return old.stage !== card.stage || old.title !== card.title
    return old.archived !== card.archived
  })
}

export function boardRefreshesTicket(
  before: Board | null | undefined,
  after: Board | null | undefined,
  repository: string,
  id: string,
  streamReady = false,
  linked: Readonly<Record<string, unknown>> = {},
): boolean {
  if (!before || !after) return true
  if (streamReady) return connectedBoardRefreshesTicket(before, after, repository, id, linked)
  if (!sameExcept(before, after, 'columns')) return true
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
          (card.repository === repository && card.id === id) ||
          !sameExcept(old, card, 'open_questions')
        )
      })
    )
  })
}
