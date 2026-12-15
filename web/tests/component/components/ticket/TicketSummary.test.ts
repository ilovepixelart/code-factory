// CF-400-R4: the ticket page shows what the ticket proved and what it did not.

import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import TicketSummary from '@/components/ticket/TicketSummary.vue'

test('a_ticket_page_shows_its_evidence_summary', () => {
  const view = mount(TicketSummary, {
    props: {
      summary: {
        gate: { held: true, commit: 'c0ffee1234', tree: 't1' },
        verdict: 'pass',
        capture: { tree: 't1', approved: false },
        not_proven: ['CF-1-R2: Given the page, then it reads well'],
      },
    },
  })

  const items = view.findAll('li').map((li) => li.text())
  expect(items).toStrictEqual([
    'Gate passed on c0ffee1, tree t1',
    'Review verdict: pass',
    'Capture not approved, tree t1',
    'CF-1-R2: Given the page, then it reads well',
  ])
  expect(view.text()).toContain('Criteria assigned to review only')
})

test('an empty evidence record makes no claim about test coverage', () => {
  const view = mount(TicketSummary, {
    props: { summary: { gate: null, verdict: '', capture: null, not_proven: [] } },
  })
  expect(view.text()).toBe('Gate not run')
})
