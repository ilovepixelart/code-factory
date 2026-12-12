// Start a named agent through the ticket page and verify its claim on both surfaces.
import { TIMEOUT, boardLoaded, expect } from './fixtures'
import { test } from './tracked_board_fixture'

test.use({ trackedSample: 'empty' })

test('e2e_a_card_shows_the_agent_working_it', async ({ tracked, page }) => {
  const writer = await tracked.api('POST', '/api/agent-definitions', {
    name: 'writer',
    runtime: 'claude',
    roles: ['spec'],
  })
  expect(writer.status, JSON.stringify(writer.json)).toBe(200)
  const created = await tracked.api('POST', '/api/tickets', {
    repository: 'sample',
    title: 'Write the release specification',
    blocked: 'Awaiting the explicit owner start',
  })
  expect(created.status).toBe(201)
  const { id } = created.json as { id: string }
  try {
    await page.goto(`${tracked.url}/tickets/sample/${id}`)
    const started = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' && response.url().endsWith(`/${id}/runs`),
    )
    await page.getByRole('button', { name: 'Start agent' }).click()
    const response = await started
    expect(response.ok(), await response.text()).toBe(true)
    await page.goto(`${tracked.url}/tickets`)
    await boardLoaded(page)
    const ticket = page
      .getByRole('listitem')
      .filter({ has: page.getByLabel(`Actions for ${id}`, { exact: true }) })
    await expect(ticket).toContainText('writer working', {
      timeout: TIMEOUT,
    })
    const roster = await tracked.api('GET', '/api/agent-definitions')
    expect(roster.json).toMatchObject({ doing: { writer: { state: 'working', id } } })
  } finally {
    await tracked.api('POST', '/api/agents/stop')
  }
})
