import { writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import type { Page } from '@playwright/test'
import {
  TIMEOUT,
  expect,
  seedInbox,
  seedRuns,
  ticketRuns,
  serve,
  toasts,
  type Served,
} from './fixtures'
import { test } from './tracked_board_fixture'

/** The page's status notice says `text`, and focus is on the page, not left on the body. */
async function expectAnnounced(page: Page, text: string): Promise<void> {
  await expect(toasts(page)).toContainText(text, { timeout: TIMEOUT })
  await expect
    .poll(() => page.evaluate(() => document.activeElement?.tagName), { timeout: TIMEOUT })
    .not.toBe('BODY')
}

async function openScreens(page: Page, served: Served): Promise<void> {
  seedInbox(served, { ticket: 'CF-2', captureTree: 'abc1234' })
  await page.goto(`${served.url}/inbox`)
}

async function answerPermission(
  served: Served,
  page: Page,
  action: 'Allow' | 'Deny',
  outcome: string,
): Promise<void> {
  const id = 'aaaaaaaaaaaa'
  seedInbox(served, { ticket: 'CF-2', permission: { id, summary: 'remove build outputs' } })
  await page.goto(`${served.url}/inbox`)
  const requests = page.getByRole('region', { name: 'Permission requests' })
  const reply = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname === `/api/permissions/${id}/${action.toLowerCase()}`,
  )
  await requests.getByRole('button', { name: action }).click()
  expect((await reply).status()).toBe(200)
  await expect(requests).toBeHidden({ timeout: TIMEOUT })
  await expectAnnounced(page, `${outcome} Bash on CF-2`)
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Inbox', exact: true })).toBeVisible()
}

test('e2e_a_permission_request_is_allowed_from_the_inbox', async ({ served, page }) => {
  await answerPermission(served, page, 'Allow', 'Allowed')
  await expect(page.getByRole('region', { name: 'Permission requests' })).toHaveCount(0)
})

test('e2e_a_permission_request_is_denied_from_the_inbox', async ({ served, page }) => {
  await answerPermission(served, page, 'Deny', 'Denied')
  await expect(page.getByRole('region', { name: 'Permission requests' })).toHaveCount(0)
})

test('e2e_a_rule_is_adopted_from_the_inbox', async ({ page }) => {
  const { served, stop } = await serve('demo')
  try {
    await page.goto(`${served.url}/inbox`)
    const rules = page.getByRole('region', { name: 'Rules to adopt' })
    await expect(rules).toContainText('Bash(pnpm install *)')
    await rules.getByRole('button', { name: 'Always allow' }).click()
    await expect(rules).toBeHidden({ timeout: TIMEOUT })
    await expectAnnounced(page, 'Always allowing Bash(pnpm install *)')
    await page.reload()
    await expect(page.getByRole('region', { name: 'Questions' })).toBeVisible()
    await expect(rules).toHaveCount(0)
  } finally {
    await stop()
  }
})

test('e2e_screens_are_approved_from_the_inbox', async ({ page, served }) => {
  await openScreens(page, served)
  const screens = page.getByRole('region', { name: 'Screens to approve' })
  await screens.getByRole('button', { name: 'Approve' }).click()

  await expect(screens).toBeHidden({ timeout: TIMEOUT })
  await expectAnnounced(page, 'Approved the screens of CF-2')
  await page.goto(`${served.url}/tickets/sample/CF-2`)
  await expect(page.getByRole('list', { name: 'Activity' })).toContainText('Approved the screens')
})

test('e2e_screens_are_sent_back_from_the_inbox', async ({ page, served }) => {
  await openScreens(page, served)
  const screens = page.getByRole('region', { name: 'Screens to approve' })
  await screens.getByRole('button', { name: 'Request changes' }).click()
  const form = page.getByRole('form', { name: 'Request changes to CF-2' })
  await form.getByRole('textbox').fill('Too dark')
  await form.getByRole('button', { name: 'Send back' }).click()

  await expect(screens).toBeHidden({ timeout: TIMEOUT })
  await page.goto(`${served.url}/tickets/sample/CF-2`)
  await expect(page.getByRole('list', { name: 'Activity' })).toContainText(
    'Sent the screens back: Too dark',
  )
})

test('e2e_request_changes_takes_focus_and_cancel_gives_it_back', async ({ page, served }) => {
  await openScreens(page, served)
  const screens = page.getByRole('region', { name: 'Screens to approve' })
  const opener = screens.getByRole('button', { name: 'Request changes' })
  await opener.click()
  const form = page.getByRole('form', { name: 'Request changes to CF-2' })

  await expect(form.getByRole('textbox')).toBeFocused()
  await form.getByRole('button', { name: 'Cancel' }).click()

  await expect(form).toHaveCount(0)
  await expect(opener).toBeFocused()
})

test('e2e_a_stopped_agent_is_restarted_from_the_inbox', async ({ page, tracked }) => {
  const now = new Date().toISOString()
  seedRuns(tracked, [
    {
      id: 'stopped',
      ticket_id: 2,
      ticket_key: 'CF-2',
      repository: 'sample',
      stage: 'build',
      started_at: now,
      ended_at: now,
      settled_at: now,
      exit_code: 1,
      halted: 'agent failed',
    },
  ])
  await page.goto(`${tracked.url}/inbox`)
  try {
    await page
      .getByRole('region', { name: /^Stopped agents/ })
      .getByRole('button', { name: 'Restart agent' })
      .click()
    await expect.poll(() => ticketRuns(tracked, 'CF-2'), { timeout: TIMEOUT }).toHaveLength(2)
  } finally {
    await tracked.api('POST', '/api/agents/stop')
  }
})

test('e2e_a_refused_merge_shows_its_reason_from_the_inbox', async ({ page, tracked }) => {
  const head = 'a'.repeat(40)
  writeFileSync(
    join(dirname(tracked.repo), 'gh'),
    `#!/bin/sh
case "$*" in
  *"pr view"*) echo '{"state":"OPEN","headRefOid":"${head}","baseRefName":"main","mergeStateStatus":"CLEAN","reviewDecision":"APPROVED","statusCheckRollup":[]}'; exit 0;;
esac
echo "the stand-in gh refused" >&2
exit 1
`,
    { mode: 0o700 },
  )
  seedInbox(tracked, {
    ticket: 'CF-2',
    pull: {
      url: 'https://github.com/o/r/pull/12',
      shippedHead: head,
      reading: { head, state: 'open', ci: 'passed', review: 'approved', base: 'main' },
    },
  })
  await page.goto(`${tracked.url}/inbox`)
  const ready = page.getByRole('region', { name: /^Ready to merge/ })
  await ready.getByRole('button', { name: 'Merge' }).click()
  await expect(ready.getByRole('alert')).toHaveText(
    'GitHub refused the merge: the stand-in gh refused',
    { timeout: TIMEOUT },
  )
  await expect(ready.getByRole('button', { name: 'Merge' })).toBeEnabled()
})

test('e2e_a_failing_check_links_to_its_pull_request', async ({ served, page }) => {
  const url = 'https://github.com/o/r/pull/13'
  seedInbox(served, { ticket: 'CF-2', pull: { url, reading: { state: 'open', ci: 'failed' } } })
  await page.goto(`${served.url}/inbox`)
  const link = page
    .getByRole('region', { name: 'Failing checks' })
    .getByRole('link', { name: 'Open pull request' })
  await expect(link).toHaveAttribute('href', url)
})

// CF-1299: a failing check on a ticket that also holds a question is drawn by its question alone.
test('e2e_a_failing_check_is_not_drawn_for_a_ticket_that_holds_a_question', async ({
  page,
  served,
}) => {
  seedInbox(served, {
    ticket: 'CF-1',
    question: { text: 'Which colour?' },
    pull: { url: 'https://github.com/o/r/pull/11', reading: { state: 'open', ci: 'failed' } },
  })
  seedInbox(served, {
    ticket: 'CF-2',
    pull: { url: 'https://github.com/o/r/pull/13', reading: { state: 'open', ci: 'failed' } },
  })
  await page.goto(`${served.url}/inbox`)
  const failing = page.getByRole('region', { name: 'Failing checks' })

  await expect(page.getByRole('region', { name: 'Questions' })).toContainText('Which colour?')
  await expect(failing).toContainText('A bug in flight')
  await expect(failing).not.toContainText('Specs written')
})

test('e2e_a_question_s_choice_is_answered_from_the_inbox', async ({ page, served }) => {
  seedInbox(served, {
    ticket: 'CF-1',
    question: { text: 'Which colour?', choices: [{ text: 'Red' }, { text: 'Blue' }] },
  })
  await page.goto(`${served.url}/inbox`)
  const questions = page.getByRole('region', { name: 'Questions' })
  await questions.getByRole('radio', { name: 'Blue' }).check()
  await questions.getByRole('button', { name: 'Answer' }).click()

  await expect(questions).toBeHidden({ timeout: TIMEOUT })
  const ticket = await served.api('GET', '/api/tickets/sample/CF-1')
  expect(ticket.json).toMatchObject({ questions: [{ text: 'Which colour?', answer: 'Blue' }] })
})

// CF-1158-R3, R6: a request the board's policy escalated says why beside its ticket.
test('e2e_an_escalated_request_shows_why_in_the_inbox', async ({ page, served }) => {
  const why = "the board's policy refused 3 requests in a row: /etc/hosts is outside your worktree"
  seedInbox(served, {
    ticket: 'CF-2',
    permission: { id: 'aaaaaaaaaaaa', summary: 'cat /etc/hosts', note: why },
  })
  await page.goto(`${served.url}/inbox`)
  const requests = page.getByRole('region', { name: 'Permission requests' })
  await expect(requests).toContainText(why)
})
