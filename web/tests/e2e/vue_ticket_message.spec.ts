import { TIMEOUT, expect, seedRuns, test } from './fixtures'

test('e2e_a_message_to_the_running_agent_shows_in_the_activity', async ({ served, page }) => {
  seedRuns(served, [
    {
      id: 'r-msg',
      ticket_key: 'CF-2',
      ticket_id: 2,
      repository: 'sample',
      stage: 'build',
      started_at: Date.now() / 1000,
      factory_id: 'browser-peer',
    },
  ])
  await page.goto(`${served.url}/tickets/sample/CF-2`)
  const field = page.getByRole('textbox', { name: 'Message to the running agent' })
  await field.waitFor({ timeout: TIMEOUT })

  await field.fill('Use files, not a database.')
  await page.getByRole('button', { name: 'Send message' }).click()

  const activity = page
    .getByRole('list', { name: 'Activity' })
    .getByRole('listitem')
    .filter({ hasText: 'You sent a message' })
  await expect(activity).toContainText('Use files, not a database.')
  await expect(field).toHaveValue('')
})

test('e2e_a_ticket_no_agent_works_has_no_message_field', async ({ served, page }) => {
  await page.goto(`${served.url}/tickets/sample/CF-1`)
  await page.getByRole('textbox', { name: 'New comment' }).waitFor({ timeout: TIMEOUT })

  await expect(page.getByRole('textbox', { name: 'Message to the running agent' })).toHaveCount(0)
})
