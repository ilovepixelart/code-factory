// CF-358 acceptance flow: agents are added, changed and removed on the Agents page, served by
// the server over the writes sample state with a stand-in agent.

import { TIMEOUT, expect, test, toasts } from './fixtures'

test('e2e_an_agent_is_added_changed_and_removed', async ({ served, writesBoard }) => {
  const notice = toasts(writesBoard)
  await writesBoard
    .getByRole('navigation', { name: 'Pages' })
    .getByRole('link', { name: 'Agents' })
    .click()
  await writesBoard.getByRole('button', { name: 'New agent' }).click()
  const form = writesBoard.getByRole('form', { name: 'New agent' })
  await form.getByRole('textbox', { name: 'Name' }).fill('writer')
  await form.getByRole('combobox', { name: 'Harness' }).selectOption('claude')
  await expect(form.getByRole('checkbox', { name: 'Spec' })).toBeChecked()
  const build = form.getByRole('checkbox', { name: 'Build' })
  await expect(build).toBeChecked()
  await build.uncheck()
  await form.getByRole('button', { name: 'Add' }).click()
  const list = writesBoard.getByRole('region', { name: /^Agents/ })
  const writer = list.getByRole('listitem', { name: 'writer' })
  await writer.waitFor({ timeout: TIMEOUT })

  await expect(writer.getByText('Spec')).toBeVisible()
  await expect(notice.getByText('Added writer')).toBeVisible()
  expect((await served.api('GET', '/api/agent-definitions')).json).toMatchObject({
    agents: [{ name: 'writer', roles: ['spec'] }],
  })

  await writer.getByRole('button', { name: 'Edit' }).click()
  const edit = writer.getByRole('form', { name: 'Edit writer' })
  await edit.getByRole('textbox', { name: 'Model' }).fill('m-2')
  await edit.getByRole('button', { name: 'Save' }).click()

  await expect(writer.getByText('m-2')).toBeVisible()
  await expect(notice.getByText('Saved writer')).toBeVisible()

  await writer.getByLabel('More actions for writer').click()
  await writesBoard.getByRole('menuitem', { name: 'Remove writer' }).click()
  await writesBoard
    .getByRole('alertdialog', { name: 'Remove agent' })
    .getByRole('button', { name: 'Remove' })
    .click()

  await expect(list.getByRole('listitem')).toHaveCount(0)
  await expect(notice.getByText('Removed writer')).toBeVisible()
  expect((await served.api('GET', '/api/agent-definitions')).json).toMatchObject({ agents: [] })
})

// CF-1273: the types and labels an agent takes are set on its form, written to agents.json and
// said on its card.
test('e2e_an_agent_is_limited_to_ticket_types_and_labels', async ({ served, writesBoard }) => {
  await writesBoard
    .getByRole('navigation', { name: 'Pages' })
    .getByRole('link', { name: 'Agents' })
    .click()
  await writesBoard.getByRole('button', { name: 'New agent' }).click()
  const form = writesBoard.getByRole('form', { name: 'New agent' })
  await form.getByRole('textbox', { name: 'Name' }).fill('scribe')
  await form.getByRole('checkbox', { name: 'Build' }).check()
  await form.getByRole('checkbox', { name: 'docs' }).check()
  await form.getByRole('textbox', { name: 'Ticket labels' }).fill('ui, web')
  await form.getByRole('button', { name: 'Add' }).click()
  const scribe = writesBoard.getByRole('listitem', { name: 'scribe' })
  await scribe.waitFor({ timeout: TIMEOUT })

  await expect(scribe.getByText('Takes only types docs · labels ui, web')).toBeVisible()
  expect((await served.api('GET', '/api/agent-definitions')).json).toMatchObject({
    agents: [{ name: 'scribe', types: ['docs'], labels: ['ui', 'web'] }],
  })
})
