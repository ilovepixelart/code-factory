// CF-1217: the pull request's state label on a card, one colour per state, readable in both
// themes, served by the server over the api sample.

import {
  TIMEOUT,
  card,
  contrast,
  expect,
  hold,
  seedInbox,
  test,
  variant,
  useTheme,
} from './fixtures'

const STATES: [string, Record<string, unknown>, string][] = [
  ['Open', { state: 'open', ci: 'passed' }, 'info'],
  ['Approved', { state: 'open', ci: 'passed', review: 'approved' }, 'success'],
  ['Draft', { state: 'open', ci: 'passed', draft: true }, 'outline'],
  ['Conflict', { state: 'open', ci: 'passed', conflict: true }, 'warning'],
  ['Checks failing', { state: 'open', ci: 'failed', other_ci: 'failed' }, 'destructive'],
  ['Checks running', { state: 'open', ci: 'pending' }, 'info'],
  ['Closed', { state: 'closed', ci: 'passed' }, 'outline'],
  ['Merged', { state: 'merged', ci: 'passed' }, 'success'],
]

test('e2e_a_pull_label_per_state_meets_the_contrast_minimum', async ({ served, page }) => {
  for (const [words, reading, tone] of STATES) {
    seedInbox(served, {
      ticket: 'CF-3',
      pull: { url: 'https://github.com/o/r/pull/3', reading },
    })
    await page.goto(`${served.url}/tickets`)
    const label = card(page, 'CF-3').getByText(words, { exact: true })
    await label.waitFor({ timeout: TIMEOUT })
    await expect(label).toHaveAttribute('data-slot', 'badge')
    expect(await variant(label), words).toBe(tone)
    await hold(page)
    for (const theme of ['light', 'dark']) {
      await useTheme(page, theme)
      expect(await contrast(label), `${words} ${theme}`).toBeGreaterThanOrEqual(4.5)
    }
  }
})
