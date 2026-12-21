import { choose } from './choose'
// CF-918 acceptance flows: the Agents page names the guarantees a harness lacks, from the list the
// real route answers, served by the server with a stand-in agent.

import { TIMEOUT, expect, test } from './fixtures'

// CF-918-A1
test('e2e_an_agent_card_names_what_its_harness_lacks', async ({ served, page }) => {
  expect(
    (await served.api('POST', '/api/connections', { name: 'login', kind: 'codex-login' })).status,
  ).toBe(200)
  for (const agent of [
    { name: 'builder', runtime: 'codex', connection: 'login', roles: ['build'] },
    { name: 'writer', runtime: 'claude', roles: ['spec'] },
  ]) {
    expect((await served.api('POST', '/api/agent-definitions', agent)).status).toBe(200)
  }
  await page.goto(`${served.url}/agents`)
  const builder = page.getByRole('listitem', { name: 'builder' })
  await builder.waitFor({ timeout: TIMEOUT })

  await expect(builder.getByText('Lacks: permission requests reach the Inbox')).toBeVisible()
  await expect(builder.getByText('permission requests reach the Inbox')).toHaveAttribute(
    'title',
    /declines native permission requests without sending them to the Inbox/,
  )
  await expect(page.getByRole('listitem', { name: 'writer' })).not.toContainText('Lacks:')
})

// CF-918-A2
test('e2e_the_agent_form_lists_what_the_picked_harness_lacks', async ({ served, page }) => {
  await page.goto(`${served.url}/agents`)
  await page.getByRole('button', { name: 'New agent' }).click()
  const form = page.getByRole('dialog', { name: 'New agent' })
  const harness = form.getByRole('combobox', { name: 'Harness' })

  await choose(harness, 'codex')

  await expect(form.getByText('This harness lacks:')).toBeVisible()
  await expect(form.getByRole('listitem')).toHaveCount(1)
  await expect(form.getByRole('listitem')).toContainText('permission requests reach the Inbox')

  await choose(harness, 'claude')

  await expect(form.getByText('This harness lacks:')).toBeHidden()
  await expect(form.getByRole('listitem')).toHaveCount(0)
})
