import { expect, test } from 'vitest'
import { goldenBoard } from '../../support/board'
import { present } from '../../support/present'
import { boardRefreshesTicket } from '@/lib/ticketBoard'
import type { Board, Card } from '@/lib/board'

function changeCard(board: Board, edit: Partial<Card>): Board {
  return {
    ...board,
    columns: {
      ...board.columns,
      spec: board.columns.spec.map((card, i) => (i === 0 ? { ...card, ...edit } : card)),
    },
  }
}

test('a question-count change refreshes the matching repository and ticket', () => {
  const board = goldenBoard()
  const card = present(board.columns.spec[0], 'sample ticket')
  const next = changeCard(board, { open_questions: card.open_questions + 1 })
  expect(boardRefreshesTicket(board, next, card.repository, card.id)).toBe(true)
  expect(boardRefreshesTicket(board, next, 'other', card.id)).toBe(false)
  expect(boardRefreshesTicket(board, next, card.repository, 'CF-999')).toBe(false)
})

test('mixed changes, moves, removals and initial snapshots retain the fallback', () => {
  const board = goldenBoard()
  const card = present(board.columns.spec[0], 'sample ticket')
  const next = changeCard(board, { open_questions: card.open_questions + 1 })
  const changed = [
    changeCard(next, { title: 'Updated title' }),
    changeCard(next, {
      runs: [
        ...card.runs,
        { id: 'r-new', stage: 'build', loop: false, iteration: 1, max_iterations: 1, attempt: 1 },
      ],
    }),
    changeCard(next, { check: { passed: true, commit: 'abc' } }),
    { ...next, problems: [...next.problems] },
    { ...next, columns: { ...next.columns, spec: next.columns.spec.slice(1) } },
    {
      ...next,
      columns: {
        ...next.columns,
        spec: next.columns.spec.slice(1),
        build: [...next.columns.build, card],
      },
    },
  ]
  for (const snapshot of changed) {
    expect(boardRefreshesTicket(board, snapshot, 'other', 'CF-999')).toBe(true)
  }
  expect(boardRefreshesTicket(null, board, card.repository, card.id)).toBe(true)
})

test('another ticket’s check update does not reload a connected detail page', () => {
  const board = goldenBoard()
  const card = present(board.columns.spec[0], 'sample ticket')
  const checked = changeCard(board, { check: { passed: true, commit: 'abc' } })
  expect(boardRefreshesTicket(board, checked, card.repository, 'CF-999', true)).toBe(false)
  const renamed = changeCard(board, { title: 'New link picker title' })
  expect(boardRefreshesTicket(board, renamed, card.repository, 'CF-999', true)).toBe(false)
})

test('a stage move refreshes linked detail while unrelated pickers can read the board stage', () => {
  const board = goldenBoard()
  const card = present(board.columns.spec[0], 'sample ticket')
  const moved: Board = {
    ...board,
    columns: {
      ...board.columns,
      spec: board.columns.spec.slice(1),
      build: [...board.columns.build, { ...card, stage: 'build' }],
    },
  }
  expect(boardRefreshesTicket(board, moved, card.repository, 'CF-999', true)).toBe(false)
  expect(
    boardRefreshesTicket(board, moved, card.repository, 'CF-999', true, { [card.id]: {} }),
  ).toBe(true)
})

test('membership changes outside the repository refresh only linked ticket details', () => {
  const board = goldenBoard()
  const removed = present(board.columns.spec[0], 'ticket removed from the board')
  const next = { ...board, columns: { ...board.columns, spec: board.columns.spec.slice(1) } }
  expect(boardRefreshesTicket(board, next, 'another-repo', 'CF-999', true)).toBe(false)
  expect(
    boardRefreshesTicket(board, next, 'another-repo', 'CF-999', true, { [removed.id]: {} }),
  ).toBe(true)
  expect(boardRefreshesTicket(board, next, removed.repository, 'CF-999', true)).toBe(true)
})
