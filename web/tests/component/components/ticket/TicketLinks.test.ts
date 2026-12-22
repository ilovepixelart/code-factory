import { RouterLinkStub } from '@vue/test-utils'
import { afterEach, describe, expect, test, vi } from 'vitest'
import type { TicketView } from '@/lib/ticket'
import { form, view } from '../../../support/ticketForm'
import { goldenBoard } from '../../../support/board'
import { present } from '../../../support/present'

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('ticket links', () => {
  test('a missing linked record uses the board, then falls back to the ID lookup', async () => {
    const shown = structuredClone(view) as TicketView
    shown.ticket.blocked_by = 'CF-884,CF-885'
    shown.linked = {}
    const board = goldenBoard()
    board.ticket_prefixes = { sample: 'APP', api: 'API' }
    const example = present(board.columns.spec[0], 'a sample card')
    board.columns.spec.push({ ...example, id: 'CF-884', repository: 'api' })
    const { page } = await form(shown, true, {}, true, board)
    const row = page.get('[aria-labelledby="links-heading"] dd ul[aria-label="Blocked by"]')
    const destinations = row
      .findAll('li')
      .map((item) => item.getComponent(RouterLinkStub).props('to'))
    expect(destinations).toEqual(['/tickets/api/CF-884', '/tickets/CF-885'])
    expect(row.text()).toContain('API-884')
    expect(row.text()).toContain('CF-885')
    page.unmount()
  })

  test('related tickets use their own repository labels and keep stable mutations', async () => {
    const shown = structuredClone(view) as TicketView
    shown.ticket.blocked_by = 'CF-14'
    shown.linked = { 'CF-14': { repository: 'web', title: 'Show the balance', stage: 'build' } }
    const board = goldenBoard()
    board.ticket_prefixes = { sample: 'APP', web: 'FE' }
    const { page, changes } = await form(shown, true, {}, true, board)
    expect(page.get('form').attributes('aria-label')).toBe('Edit ticket APP-1')
    const row = page.get('[aria-labelledby="links-heading"] dd ul[aria-label="Blocked by"]')
    const link = row.getComponent(RouterLinkStub)
    expect(link.props('to')).toBe('/tickets/web/CF-14')
    expect(link.text()).toContain('FE-14')
    await row.get('button[aria-label="Remove FE-14 from Blocked by"]').trigger('click')
    expect(changes).toEqual(['DELETE /api/tickets/sample/CF-1/links/blocked_by/CF-14'])
    page.unmount()
  })

  test('removing_a_link_names_it_in_the_path_and_sends_no_body', async () => {
    const shown = structuredClone(view) as { ticket: Record<string, unknown> }
    shown.ticket.blocked_by = 'CF-2'
    const { page, changes, bodies } = await form(shown)

    await page.get('[aria-label="Remove CF-2 from Blocked by"]').trigger('click')

    expect(changes).toEqual(['DELETE /api/tickets/sample/CF-1/links/blocked_by/CF-2'])
    expect(bodies).toEqual([null])
    page.unmount()
  })

  // A ticket of another repository has no stage the page knows: no empty badge stands for it.
  test('a_link_of_unknown_stage_draws_no_badge', async () => {
    const shown = structuredClone(view) as { ticket: Record<string, unknown> }
    shown.ticket.blocked_by = 'WEB-9'
    const { page } = await form(shown, true)

    const row = page.get('[aria-labelledby="links-heading"] dd ul[aria-label="Blocked by"]')
    expect(row.text()).toContain('WEB-9')
    expect(row.findAll('[data-slot="badge"]').filter((b) => b.text() === '')).toHaveLength(0)
    page.unmount()
  })

  test('a_link_to_another_repository_leads_there_with_its_title_and_stage', async () => {
    const shown = structuredClone(view) as {
      ticket: Record<string, unknown>
      linked: Record<string, unknown>
    }
    shown.ticket.blocked_by = 'CF-14'
    shown.linked = { 'CF-14': { repository: 'web', title: 'Show the balance', stage: 'build' } }
    const { page } = await form(shown, true)

    const row = page.get('[aria-labelledby="links-heading"] dd ul[aria-label="Blocked by"]')
    const link = row.getComponent(RouterLinkStub)
    expect(link.props('to')).toBe('/tickets/web/CF-14')
    expect(link.text()).toBe('CF-14Show the balanceBuild')
    page.unmount()
  })

  // A dd takes no group role (axe definition-list, aria-allowed-role): each kind's tickets are a list.
  test('each_kind_lists_its_tickets_as_list_items_inside_a_plain_dd', async () => {
    const shown = structuredClone(view) as { ticket: Record<string, unknown> }
    shown.ticket.blocked_by = 'CF-2'
    const { page } = await form(shown, true)

    const dds = page.findAll('[aria-labelledby="links-heading"] dl > dd')
    expect(dds.map((dd) => dd.attributes('role'))).toEqual(dds.map(() => undefined))
    const blocked = page.get('[aria-labelledby="links-heading"] dd > ul[aria-label="Blocked by"]')
    expect(blocked.findAll(':scope > li').map((li) => li.text())).toEqual([
      expect.stringContaining('CF-2'),
    ])
    page.unmount()
  })
})
