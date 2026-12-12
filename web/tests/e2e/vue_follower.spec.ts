// CF-231 acceptance flow: the checks run from the Vue ticket page, served by the server
// over the writes sample state.

import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { TIMEOUT, expect, git } from './fixtures'
import { test } from './tracked_board_fixture'

test('e2e_checks_run_from_the_ticket_page', async ({ tracked, page: browserPage }) => {
  const root = tracked.repo
  mkdirSync(join(root, '.code-factory'), { recursive: true })
  writeFileSync(
    join(root, '.code-factory', 'config.toml'),
    '[checks]\ncommand = "true"\n[agents]\nsandbox = false\n',
  )
  const head = git(root, 'rev-parse', 'ticket/cf-2')
  await browserPage.goto(`${tracked.url}/tickets/sample/CF-2`)
  const page = browserPage.getByRole('main')
  // Wait for the follower's initial check before requesting a manual rerun.
  await expect(page.getByText('Checks passed on')).toBeVisible({ timeout: TIMEOUT })
  const requested = browserPage.waitForResponse(
    (response) => response.url().endsWith('/CF-2/checks') && response.request().method() === 'POST',
  )
  await page.getByRole('button', { name: 'Run checks' }).click()
  expect((await requested).ok()).toBe(true)
  const result = page.getByLabel('Checks').getByText('Checks passed on')
  await result.waitFor({ timeout: TIMEOUT })
  const shown = await result.innerText()

  expect(shown.split(/\s+/).filter(Boolean)).toStrictEqual([
    'Checks',
    'passed',
    'on',
    head.slice(0, 7),
  ])
})
