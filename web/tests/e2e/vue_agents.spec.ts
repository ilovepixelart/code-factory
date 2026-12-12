import { TIMEOUT, expect, toasts, ticketRuns } from './fixtures'
import { test as base } from './tracked_board_fixture'

const test = base.extend<{ ticketId: string }>({
  ticketId: async ({ tracked, page }, use) => {
    const created = await tracked.api('POST', '/api/tickets', {
      repository: 'sample',
      title: 'Plan the release',
      blocked: 'Waiting for the owner start',
    })
    expect(created.status).toBe(201)
    const { id } = created.json as { id: string }
    await page.goto(`${tracked.url}/tickets/sample/${id}`)
    try {
      await use(id)
    } finally {
      await tracked.api('POST', '/api/agents/stop')
    }
  },
})
test.use({ trackedSample: 'empty' })

test('e2e_an_agent_starts_and_stops_from_the_page', async ({ tracked: served, page, ticketId }) => {
  const section = page.getByRole('region', { name: /^Agent/ })
  await section.getByRole('button', { name: /^Options:/ }).click()
  await section.getByRole('switch', { name: 'Loop until done' }).check()
  await section.getByRole('button', { name: 'Start agent' }).click()
  const running = section.getByText('Iteration 1 on Spec')
  await running.waitFor({ timeout: TIMEOUT })
  const looping = (await running.innerText()).includes('looping')
  const started = ticketRuns(served, ticketId)
  await section.getByRole('button', { name: 'Stop agent' }).click()
  await section.getByRole('button', { name: 'Start agent' }).waitFor({ timeout: TIMEOUT })
  const ended = ticketRuns(served, ticketId)

  expect(looping).toBe(true)
  expect(started).toMatchObject([{ looping: true, exit_code: null }])
  expect(ended).toMatchObject([{ exit_code: -15 }])
})

test('e2e_every_agent_stops_and_resumes', async ({ tracked: served, page, ticketId }) => {
  await page
    .getByRole('region', { name: /^Agent/ })
    .getByRole('button', { name: 'Start agent' })
    .click()
  await page
    .getByRole('region', { name: /^Agent/ })
    .getByText('Iteration 1 on Spec')
    .waitFor({ timeout: TIMEOUT })
  await page.keyboard.press('ControlOrMeta+k')
  await page.getByRole('combobox', { name: 'Search commands' }).fill('Stop every')
  await page.keyboard.press('Enter')
  const notice = page.getByRole('region', { name: 'Agents are stopped' })
  await notice.waitFor({ timeout: TIMEOUT })
  const onBoard = page.url().endsWith('/tickets')
  const halted = (await served.api('GET', '/api/agents')).json
  await page.goto(`${served.url}/tickets/sample/${ticketId}`)
  await page
    .getByRole('region', { name: /^Agent/ })
    .getByRole('button', { name: 'Start agent' })
    .click()
  await toasts(page)
    .getByText('agents are stopped; resume them on the board or with code-factory resume')
    .waitFor({ timeout: TIMEOUT })
  await page.goto(`${served.url}/tickets`)
  await notice.getByRole('button', { name: 'Resume agents' }).click()
  await notice.waitFor({ state: 'hidden', timeout: TIMEOUT })

  expect(onBoard).toBe(true)
  expect(halted).toMatchObject({ halted_at: expect.any(Number) })
  expect((await served.api('GET', '/api/agents')).json).toMatchObject({ halted_at: null })
  expect(ticketRuns(served, ticketId)).toMatchObject([{ exit_code: -15 }])
})
