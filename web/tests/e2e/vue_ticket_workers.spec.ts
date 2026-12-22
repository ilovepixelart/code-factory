// CF-1184 acceptance flows: a session subagent whose tool call names a ticket's worktree shows on
// that ticket's card, its ticket page and the Team page, and leaves the card once it stops. Served
// by the server over the writes sample without the run follower; the subagent's hook events
// are captured as the hooks capture them.

import { mkdirSync } from 'node:fs'
import type { Locator, Page } from '@playwright/test'
import { type Served, TIMEOUT, card, expect, git, seedSession, test } from './fixtures'

const SESSION = 's-coordinator'
const AGENT = 'a1b2c3d4'

/** Record a coordinator's subagent and its outstanding tool call in the sample checkout. */
function recordWorker(served: Served, cwd: string, stopped = false): void {
  mkdirSync(cwd, { recursive: true })
  git(cwd, 'init', '-b', 'main')
  served.command(['track', cwd])
  const agent = { agent_id: AGENT, agent_type: 'ticket-worker' }
  const events = [
    { hook_event_name: 'SessionStart', cwd },
    { hook_event_name: 'SubagentStart', cwd, ...agent },
    {
      hook_event_name: 'PreToolUse',
      cwd,
      ...agent,
      tool_name: 'Bash',
      tool_use_id: 't-1',
      tool_input: { command: `cd ${cwd}/.code-factory/worktrees/CF-3 && cargo test` },
    },
  ]
  if (stopped) events.push({ hook_event_name: 'SubagentStop', cwd, ...agent })
  seedSession(served, SESSION, Date.now() / 1000, events)
}

function badge(scope: Page | Locator) {
  return scope.getByRole('link', { name: /ticket-worker a1b2/ })
}

// CF-1184-A1, CF-1184-A2: the card, the ticket page and the Team page name the subagent.
test('e2e_a_subagent_shows_on_its_card_its_ticket_and_the_team_page', async ({
  served,
  page,
}, info) => {
  recordWorker(served, info.outputPath('sample'))

  await page.goto(`${served.url}/tickets`)
  const wc3 = card(page, 'CF-3')
  await expect(badge(wc3)).toHaveAccessibleName(/^Running ticket-worker a1b2: Bash cd .* \d+s$/, {
    timeout: TIMEOUT,
  })
  await expect(badge(wc3)).toHaveAttribute('href', `/sessions/${SESSION}`)
  await expect(badge(page)).toHaveCount(1)

  await page.goto(`${served.url}/tickets/sample/CF-3`)
  const agents = page.getByRole('list', { name: 'Session subagents at work' })
  await expect(badge(agents)).toContainText('Running ticket-worker a1b2', { timeout: TIMEOUT })

  await page.goto(`${served.url}/team`)
  const working = page.getByRole('table', { name: 'Working' }).getByRole('row')
  // The command text also contains CF-3 in the worktree path. Check the ticket link itself.
  const ticket = working
    .filter({ hasText: 'ticket-worker a1b2' })
    .getByRole('link', { name: 'SAM-3', exact: true })
  await expect(ticket).toHaveAttribute('href', '/tickets/sample/CF-3', { timeout: TIMEOUT })
})

// CF-1184-A3: once the subagent stops, its card shows no badge.
test('e2e_a_stopped_subagent_leaves_its_card', async ({ served, page }, info) => {
  recordWorker(served, info.outputPath('sample'), true)

  await page.goto(`${served.url}/tickets`)
  await card(page, 'CF-3').waitFor({ timeout: TIMEOUT })

  await expect(badge(page)).toHaveCount(0)
})
