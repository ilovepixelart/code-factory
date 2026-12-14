import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import QueueWait from '@/components/flow/QueueWait.vue'
import { goldenBoard, memoryRouter, provideBoard } from '../../support/board'
import { present } from '../../support/present'

test('current capacity holds show oldest decisions first and omit claimed tickets', () => {
  const board = goldenBoard()
  const card = present(Object.values(board.columns).flat()[0], 'sample card')
  const held = { ...card, queue_reason: 'waiting_for_capacity' as const }
  delete held.holder
  delete held.queue_decided_at
  delete card.queue_reason
  board.columns = {
    spec: [],
    build: [
      { ...held, id: 'CF-1' },
      { ...held, id: 'CF-2', queue_decided_at: '2026-01-01T00:00:00Z' },
      { ...held, id: 'CF-3', holder: 'claimed' },
      { ...held, id: 'CF-4', queue_decided_at: '2025-01-01T00:00:00Z' },
      { ...card, id: 'CF-5' },
    ],
    review: [],
    merged: [],
  }
  const view = mount(QueueWait, {
    global: { plugins: [memoryRouter()], provide: provideBoard(board) },
  })
  expect(view.findAll('a').map((a) => a.text())).toEqual(['CF-4', 'CF-2', 'CF-1'])
  expect(view.text()).toContain('Time unknown')
  view.unmount()
})
