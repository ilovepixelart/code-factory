import { choose } from './choose'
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
  const form = writesBoard.getByRole('dialog', { name: 'New agent' })
  await form.getByRole('textbox', { name: 'Name' }).fill('writer')
  const harness = form.getByRole('combobox', { name: 'Harness' })
  await choose(harness, 'claude')
  const models = form.getByRole('button', { name: 'Models of claude' })
  await models.click()
  await writesBoard.getByRole('menuitemradio', { name: 'sonnet' }).click()
  await expect(form.getByRole('textbox', { name: 'Model' })).toHaveValue('sonnet')
  await choose(harness, 'codex')
  await expect(models).toHaveCount(0)
  await choose(harness, 'claude')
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
    agents: [{ name: 'writer', roles: ['spec'], model: 'sonnet' }],
  })

  await writer.getByRole('button', { name: 'Edit' }).click()
  const edit = writesBoard.getByRole('dialog', { name: 'Edit writer' })
  const model = edit.getByRole('textbox', { name: 'Model' })
  await expect(model).toHaveValue('sonnet')
  await edit.getByRole('button', { name: 'Models of claude' }).click()
  await writesBoard.getByRole('menuitem', { name: 'Use harness default' }).click()
  await expect(model).toHaveValue('')
  await model.fill('m-2')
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
  const form = writesBoard.getByRole('dialog', { name: 'New agent' })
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

test('a_codex_model_is_offered_when_the_agent_is_reopened', async ({ served, writesBoard }) => {
  expect(
    (await served.api('POST', '/api/connections', { name: 'login', kind: 'codex-login' })).status,
  ).toBe(200)
  await writesBoard.route('**/api/connection-status', (route) =>
    route.fulfill({
      json: {
        connections: [
          {
            name: 'login',
            answers: true,
            models: [{ id: 'gpt-6.3-astra', context: null, loaded: null }],
            problem: '',
          },
        ],
        reach: {},
        local: [],
      },
    }),
  )
  await writesBoard
    .getByRole('navigation', { name: 'Pages' })
    .getByRole('link', { name: 'Agents' })
    .click()
  await writesBoard.getByRole('button', { name: 'New agent' }).click()
  const form = writesBoard.getByRole('dialog', { name: 'New agent' })
  await form.getByRole('textbox', { name: 'Name' }).fill('codex-test')
  await choose(form.getByRole('combobox', { name: 'Harness' }), 'codex')
  await expect(form.getByRole('button', { name: 'Add' })).toBeDisabled()
  await choose(form.getByRole('combobox', { name: 'Connection' }), 'login')
  await form.getByRole('button', { name: 'Models of login' }).click()
  await writesBoard.getByRole('menuitemradio', { name: 'gpt-6.3-astra' }).click()
  await form.getByRole('button', { name: 'Add' }).click()
  const agent = writesBoard
    .getByRole('region', { name: /^Agents/ })
    .getByRole('listitem', { name: 'codex-test' })
  await expect(agent).toBeVisible()
  await writesBoard.reload()
  await agent.getByRole('button', { name: 'Edit' }).click()
  const edit = writesBoard.getByRole('dialog', { name: 'Edit codex-test' })
  const model = edit.getByRole('textbox', { name: 'Model' })
  await expect(model).toHaveValue('gpt-6.3-astra')
  await model.fill('')
  await edit.getByRole('button', { name: 'Models of login' }).click()
  await writesBoard.getByRole('menuitemradio', { name: 'gpt-6.3-astra' }).click()
  await expect(model).toHaveValue('gpt-6.3-astra')
})
