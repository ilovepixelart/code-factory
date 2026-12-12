// CF-671 acceptance: the ticket page's Agent section says how the repository's monthly budget
// stands, served by the server over the writes sample.

import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, git, seedRuns, test } from './fixtures'

test('e2e_the_ticket_page_says_the_month_budget_is_reached', async ({
  served,
  writesBoard,
}, info) => {
  const root = info.outputPath('sample')
  mkdirSync(join(root, '.code-factory'), { recursive: true })
  git(root, 'init', '-b', 'main')
  writeFileSync(join(root, '.code-factory', 'config.toml'), '[agents]\nmonthly_budget_usd = 2\n')
  served.command(['track', root])
  const now = Date.now() / 1000
  seedRuns(served, [
    {
      id: 'e2e-month',
      ticket_key: 'CF-2',
      ticket_id: 2,
      repository: 'sample',
      stage: 'build',
      started_at: now,
      ended_at: now,
      settled_at: now,
      exit_code: 0,
      cost: 5,
    },
  ])
  await writesBoard.goto(`${served.url}/tickets/sample/CF-2`)

  await expect(writesBoard.getByLabel('Month budget')).toHaveText(
    'Month budget: $5.00 of $2.00, reached',
  )
})
