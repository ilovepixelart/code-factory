// CF-1216 acceptance: a cost the board estimated from a run's tokens is marked as an estimate
// where it shows, served by the server over the writes sample.

import { expect, seedRuns, test } from './fixtures'

test('e2e_an_estimated_cost_is_marked_on_flow_the_card_and_the_ticket', async ({
  served,
  writesBoard,
}) => {
  const now = Date.now() / 1000
  const run = (id: string, ticket: string, agent: string, more: object) => ({
    id,
    ticket_id: Number(ticket.slice(3)),
    ticket_key: ticket,
    repository: 'sample',
    branch: '',
    worktree: '',
    stage: 'build',
    pid: 2_147_483_647,
    started_at: now - 600,
    log: '',
    settled_at: now - 60,
    exit_code: 0,
    ended_at: now - 60,
    agent,
    ...more,
  })
  const runs = [
    run('e2e-reported', 'CF-2', '', { cost: 1.2, tokens: 52_000 }),
    run('e2e-hosted', 'CF-2', 'flint', { cost: 2.05, cost_estimated: true, tokens: 3_000_233 }),
    run('e2e-local', 'CF-1', 'qwen-local', { cost: 0, cost_estimated: true, tokens: 812_000 }),
  ]
  seedRuns(served, runs)

  const report = writesBoard.waitForResponse((r) => new URL(r.url()).pathname === '/api/flow')
  await writesBoard.goto(`${served.url}/flow`)
  expect(await (await report).json()).toMatchObject({
    agents: [
      { agent: 'flint', cost: 2.05, estimated: true },
      { agent: 'qwen-local', cost: 0, estimated: true },
      { agent: 'the default agent', cost: 1.2 },
    ],
  })

  await writesBoard.goto(`${served.url}/tickets`)
  const chip = writesBoard.getByText('~$3.25 of $2.50', { exact: true })
  await expect(chip).toBeVisible()
  const title = await chip.getAttribute('title')

  await writesBoard.goto(`${served.url}/tickets/sample/CF-2`)
  const spend = writesBoard.getByRole('heading', { name: /^Agent/ }).getByText('~$3.25')

  expect(title).toContain("estimated from the runs' tokens")
  await expect(spend).toBeVisible()
})
