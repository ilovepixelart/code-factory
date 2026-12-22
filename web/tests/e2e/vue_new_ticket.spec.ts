import { choose } from './choose'
// CF-224 acceptance flows: the new ticket dialog of the Vue board, served by the server over
// the writes sample state.

import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { Locator, Page } from '@playwright/test'
import {
  TIMEOUT,
  card,
  contrast,
  expect,
  test,
  toasts,
  addLabels,
  git,
  type Served,
  captureDesign,
  useTheme,
} from './fixtures'

const FEATURE = '## Goal\n\nWhat it lets someone do.\n'
const BUG = '## Steps\n\n1. \n\n## Expected\n\n## Actual\n'

function trackTemplates(served: Served, root: string): void {
  const templates = join(root, '.code-factory', 'templates')
  mkdirSync(templates, { recursive: true })
  git(root, 'init', '-b', 'main')
  writeFileSync(join(templates, 'ticket-feature.md'), FEATURE)
  writeFileSync(join(templates, 'ticket-bug.md'), BUG)
  served.command(['track', root])
}

function dialog(page: Page): Locator {
  return page.getByRole('dialog', { name: 'New ticket' })
}

test('e2e_a_ticket_is_created_from_the_dialog', async ({ served, writesBoard }, info) => {
  trackTemplates(served, info.outputPath('sample'))
  trackTemplates(served, info.outputPath('second'))
  await writesBoard.keyboard.press('n')
  const form = dialog(writesBoard)
  await form.waitFor({ timeout: TIMEOUT })
  const description = form.getByRole('textbox', { name: 'Description' })
  await expect.poll(() => description.inputValue()).toBe(FEATURE)
  await expect(form.getByRole('textbox', { name: 'Title', exact: true })).toBeFocused()
  await form.getByLabel('Repositories').click()
  await expect(form.page().getByRole('listbox').getByRole('option')).toHaveText([
    'sample',
    'second',
  ])
  await form.page().keyboard.press('Escape')
  const repositories = form.getByLabel('Repositories')
  await expect(repositories).toBeFocused()
  await repositories.press('ArrowDown')
  const search = form.page().getByRole('combobox', { name: 'Search repositories' })
  await expect(search).toBeFocused()
  const chosen = writesBoard.getByRole('option', { name: 'sample', selected: true })
  await chosen.hover()
  await expect(chosen).toHaveAttribute('data-highlighted', '')
  const box = chosen.getByTestId('repository-box')
  for (const theme of ['light', 'dark']) {
    await useTheme(writesBoard, theme)
    expect(
      await contrast(box.getByTestId('repository-check')),
      theme + ' check mark',
    ).toBeGreaterThanOrEqual(3)
    expect(await contrast(box, true), theme + ' selected box').toBeGreaterThanOrEqual(3)
  }
  await search.fill('sec')
  await expect(form.page().getByRole('listbox').getByRole('option')).toHaveText(['second'])
  await search.press('Escape')
  await expect(repositories).toBeFocused()
  await choose(form.getByLabel('Type'), 'bug')
  await expect.poll(() => description.inputValue()).toBe(BUG)
  await form.getByRole('textbox', { name: 'Title', exact: true }).fill('Crash on save')
  await addLabels(form, 'ui', 'data')
  await form.getByRole('button', { name: 'Create ticket' }).click()
  await form.waitFor({ state: 'hidden', timeout: TIMEOUT })
  await expect(
    card(writesBoard, 'CF-8').getByRole('button', { name: 'Actions for SAM-8' }),
  ).toBeAttached({ timeout: TIMEOUT })
  await expect(toasts(writesBoard)).toContainText(/Created SAM-8/)
  expect(await served.fields('CF-8')).toMatchObject({
    title: 'Crash on save',
    type: 'bug',
    labels: 'ui, data',
    description: BUG.trimEnd(),
  })
})

test('e2e_a_dismissed_draft_is_kept_and_a_created_one_is_not', async ({
  served,
  writesBoard,
}, info) => {
  trackTemplates(served, info.outputPath('sample'))
  await writesBoard.keyboard.press('n')
  const form = dialog(writesBoard)
  const title = form.getByRole('textbox', { name: 'Title', exact: true })
  const description = form.getByRole('textbox', { name: 'Description' })
  await expect.poll(() => description.inputValue()).toBe(FEATURE)
  await title.fill('Half typed')
  await description.fill('My own words.')
  await writesBoard.keyboard.press('Escape')
  await form.waitFor({ state: 'hidden', timeout: TIMEOUT })
  await writesBoard.keyboard.press('n')
  await form.waitFor({ timeout: TIMEOUT })

  await expect(title).toHaveValue('Half typed')
  await expect(description).toHaveValue('My own words.')

  await form.getByRole('button', { name: 'Create ticket' }).click()
  await form.waitFor({ state: 'hidden', timeout: TIMEOUT })
  await writesBoard.keyboard.press('n')
  await form.waitFor({ timeout: TIMEOUT })

  await expect(title).toHaveValue('')
  await expect.poll(() => description.inputValue()).toBe(FEATURE)
})

test('e2e_an_edited_description_is_kept', async ({ served, writesBoard }, info) => {
  trackTemplates(served, info.outputPath('sample'))
  await writesBoard.getByRole('button', { name: 'New ticket', exact: true }).click()
  const form = dialog(writesBoard)
  const description = form.getByRole('textbox', { name: 'Description' })
  await expect.poll(() => description.inputValue()).toBe(FEATURE)
  await description.fill('My own words.')
  const template = writesBoard.waitForResponse((r) => r.url().endsWith('/templates/bug'), {
    timeout: TIMEOUT,
  })
  await choose(form.getByLabel('Type'), 'bug')
  // The bug template arrives and is passed over: the description is no longer a template.
  await (await template).finished()

  await expect(description).toHaveValue('My own words.')
  expect((await served.api('GET', '/api/tickets/sample/CF-8')).status).toBe(404)
})

test('e2e_a_refused_ticket_keeps_the_dialog', async ({ served, writesBoard }, info) => {
  trackTemplates(served, info.outputPath('sample'))
  await writesBoard.getByRole('button', { name: 'New ticket', exact: true }).click()
  const form = dialog(writesBoard)
  await form.getByRole('textbox', { name: 'Title' }).fill('Too far')
  await choose(form.getByLabel('Type'), 'bug')
  await form.getByRole('button', { name: 'More properties' }).click()
  await form.getByLabel('Caused by').fill('CF-9999')
  await form.getByRole('button', { name: 'Create ticket' }).click()
  await form.getByRole('alert').getByText('no ticket CF-9999').waitFor({ timeout: TIMEOUT })
  // The refusal is handled to its end, where a created ticket would close the dialog.
  await expect(form.getByRole('button', { name: 'Create ticket' })).toBeEnabled()
  await expect(form).toBeVisible()
  await expect(form.getByRole('textbox', { name: 'Title' })).toHaveValue('Too far')
  await expect(form.getByLabel('Caused by')).toHaveValue('CF-9999')
  await form.getByRole('button', { name: 'Cancel' }).click()
  await form.waitFor({ state: 'hidden', timeout: TIMEOUT })

  expect((await served.api('GET', '/api/tickets/sample/CF-8')).status).toBe(404)
})

// CF-817-R3: with a ticket's panel open on the board, the board's sheet and the panel's child
// sheet are both in the page, and no id is used twice.
test('e2e_no_id_is_used_twice_with_a_panel_open', async ({ writesBoard }) => {
  await card(writesBoard, 'CF-2').getByRole('link', { name: 'A bug in flight' }).click()
  await writesBoard.getByRole('button', { name: 'New child ticket' }).waitFor({ timeout: TIMEOUT })

  const repeated = await writesBoard.evaluate(() => {
    const ids = [...document.querySelectorAll('[id]')].map((e) => e.id)
    return [...new Set(ids.filter((id, i) => ids.indexOf(id) !== i))]
  })

  expect(repeated).toStrictEqual([])
})

test('e2e_an_empty_title_is_refused_in_the_page', async ({ served, writesBoard }, info) => {
  trackTemplates(served, info.outputPath('sample'))
  await writesBoard.keyboard.press('n')
  const form = dialog(writesBoard)
  await form.waitFor({ timeout: TIMEOUT })
  const title = form.getByRole('textbox', { name: 'Title', exact: true })
  await form.getByRole('button', { name: 'Create ticket' }).click()

  await expect(form.getByRole('alert')).toHaveText('Give the ticket a title')
  await expect(title).toHaveAttribute('aria-invalid', 'true')
  await expect(title).toBeFocused()
  await expect(form).toBeVisible()
  expect((await served.api('GET', '/api/tickets/sample/CF-8')).status).toBe(404)
})

test('e2e_repository_navigation_has_no_projects_redirect', async ({ served, writesBoard }) => {
  await writesBoard.goto(served.url + '/repositories')
  await expect(writesBoard.getByRole('heading', { name: 'Repository readiness' })).toBeVisible()
  await writesBoard.goto(served.url + '/projects')
  await expect(writesBoard.getByText('Nothing at this address')).toBeVisible()
  await expect(writesBoard).toHaveURL(served.url + '/projects')
})

test('new ticket keeps the draft through a failed list, retry and group refusal on a phone', async ({
  api,
  page,
}) => {
  let reads = 0
  const posts: unknown[] = []
  await page.route('**/api/project-groups', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/projects', (route) =>
    ++reads === 1
      ? route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
      : route.fulfill({ json: ['web', 'api'] }),
  )
  await page.route('**/api/repositories/*/templates/*', (route) =>
    route.fulfill({ json: { text: 'Template' } }),
  )
  await page.route('**/api/ticket-groups', (route) => {
    posts.push(route.request().postDataJSON())
    return route.fulfill({ status: 409, json: { detail: 'Review the repository assignments.' } })
  })
  await page.goto(api.url + '/agents')
  await page.setViewportSize({ width: 1024, height: 660 })
  await useTheme(page, 'dark')
  const opener = page.getByRole('button', { name: 'New ticket', exact: true })
  await opener.click()
  const form = dialog(page)
  const title = form.getByRole('textbox', { name: 'Title', exact: true })
  await expect(title).toBeFocused()
  await title.fill('Share the delivery date')
  await expect(form.getByRole('alert')).toBeInViewport()
  await expect(form.getByRole('link', { name: 'Add repository' })).toHaveCount(0)
  await expect(form.getByRole('button', { name: 'Create ticket' })).toBeDisabled()
  await captureDesign(page, 'ticket-editor-retry')
  await form.getByRole('button', { name: 'Read again' }).click()
  await expect(title).toHaveValue('Share the delivery date')
  await form.getByLabel('Repositories').click()
  await page.getByRole('option', { name: 'api', exact: true }).click()
  await page.keyboard.press('Escape')
  await page.setViewportSize({ width: 360, height: 600 })
  const groups = form.getByRole('button', { name: 'Saved repository groups' })
  await groups.press('Enter')
  await expect(groups).toHaveAttribute('aria-expanded', 'true')
  await expect(groups.getByTestId('disclosure-chevron')).toHaveCSS('rotate', '90deg')
  await groups.scrollIntoViewIfNeeded()
  await captureDesign(page, 'disclosure-ticket-mobile')
  await groups.press('Space')
  await expect(groups).toHaveAttribute('aria-expanded', 'false')
  await expect(groups).toBeFocused()
  await expect(title).toHaveValue('Share the delivery date')
  expect(posts).toHaveLength(0)
  const send = form.getByRole('button', { name: 'Create 2 tickets' })
  await expect(send).toBeInViewport()
  await send.click()
  await expect(form.getByRole('alert')).toHaveText('Review the repository assignments.')
  await expect(form.getByRole('alert')).toBeInViewport()
  await expect(send).toBeInViewport()
  expect(
    await form.evaluate((el) => {
      const body = el.querySelector('[data-editor-body]')
      return [el.scrollWidth - el.clientWidth, body && body.scrollWidth - body.clientWidth]
    }),
  ).toStrictEqual([0, 0])
  await captureDesign(page, 'ticket-editor-mobile')
  await page.keyboard.press('Escape')
  await expect(form).toHaveCount(0)
  await page.keyboard.press('n')
  await expect(title).toHaveValue('Share the delivery date')
  await expect(send).toBeEnabled()
  await form.getByRole('button', { name: 'Cancel' }).click()
  expect(posts).toStrictEqual([
    expect.objectContaining({ title: 'Share the delivery date', repositories: ['web', 'api'] }),
  ])
})

test('new ticket blocks Escape while sending and surfaces a late refusal after Back', async ({
  page,
  api,
}) => {
  const { promise, resolve }: PromiseWithResolvers<void> = Promise.withResolvers()
  let posted = 0
  await page.route('**/api/projects', (route) => route.fulfill({ json: ['sample'] }))
  await page.route('**/api/tickets', async (route) => {
    posted++
    await promise
    return route.fulfill({ status: 409, json: { detail: 'Issue already assigned' } })
  })
  await page.goto(api.url + '/agents')
  const opener = page.getByRole('button', { name: 'New ticket', exact: true })
  await opener.click()
  const form = dialog(page)
  try {
    await form.getByRole('textbox', { name: 'Title', exact: true }).fill('Only once')
    await form.getByRole('button', { name: 'Create ticket' }).click()
    await expect(form.getByRole('button', { name: 'Cancel' })).toBeDisabled()
    await page.keyboard.press('Escape')
    await expect(form).toBeVisible()
    await page.goBack()
    await expect(form).toHaveCount(0)
    await expect(opener).toBeFocused()
  } finally {
    resolve()
  }
  await expect(page.getByText('Issue already assigned')).toBeVisible()
  await opener.click()
  await expect(form.getByRole('textbox', { name: 'Title', exact: true })).toHaveValue('Only once')
  expect(posted).toBe(1)
})

test('new child owns shortcuts until the editor closes over the ticket panel', async ({
  writesBoard: page,
}) => {
  await card(page, 'CF-2').click()
  const panel = page.getByRole('dialog', { name: /CF-2$/ })
  const start = panel.getByRole('button', { name: 'Start agent', exact: true })
  await expect(start).toBeEnabled()
  await page.route('**/api/tickets/*/*/runs', (route) => route.abort())
  // Count activations without ever starting an agent, including in the positive control.
  await start.evaluate((button) => {
    button.addEventListener(
      'click',
      (event) => {
        event.preventDefault()
        event.stopImmediatePropagation()
        button.setAttribute('data-activated', 'true')
      },
      true,
    )
  })
  await panel.getByRole('button', { name: 'New child ticket' }).click()
  const child = dialog(page)
  const cancel = child.getByRole('button', { name: 'Cancel' })
  await cancel.press('s')
  await cancel.click()
  await expect(child).toHaveCount(0)
  await expect(start).toBeVisible()
  await expect(start).not.toHaveAttribute('data-activated', 'true')
  await page.keyboard.press('s')
  await expect(start).toHaveAttribute('data-activated', 'true')
})

test('Enter on a repository group never submits the surrounding ticket', async ({ page, api }) => {
  const writes: unknown[] = []
  const groups: unknown[] = []
  await page.route('**/api/projects', (route) => route.fulfill({ json: ['web', 'api'] }))
  await page.route('**/api/repositories/*/templates/*', (route) =>
    route.fulfill({ json: { text: 'Example' } }),
  )
  const initialRead: PromiseWithResolvers<void> = Promise.withResolvers()
  await page.route('**/api/project-groups', async (route) => {
    if (route.request().method() === 'GET') {
      await initialRead.promise
      return route.fulfill({ json: groups })
    }
    const group: unknown = route.request().postDataJSON()
    groups.push(group)
    writes.push(['group', group])
    return route.fulfill({ json: { notice: 'Saved' } })
  })
  await page.route('**/api/ticket-groups', (route) => {
    writes.push(['tickets', route.request().postDataJSON()])
    return route.fulfill({ status: 409, json: { detail: 'Unexpected ticket creation.' } })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(api.url + '/agents')
  await page.getByRole('button', { name: 'New ticket', exact: true }).click()
  const form = dialog(page)
  const title = form.getByRole('textbox', { name: 'Title', exact: true })
  await title.fill('Keep this title')
  await form.getByLabel('Repositories').click()
  await page.getByRole('option', { name: 'api', exact: true }).click()
  await page.keyboard.press('Escape')
  const toggle = form.getByRole('button', { name: 'Saved repository groups' })
  await toggle.click()
  const group = form.getByRole('textbox', { name: 'Group name' })
  const saveGroup = form.getByRole('button', { name: 'Save group' })
  try {
    await group.fill('Client and service')
    await expect(form.getByText('Loading saved groups…')).toBeVisible()
    await expect(saveGroup).toBeDisabled()
    await group.press('Enter')
  } finally {
    initialRead.resolve()
  }
  // Enter while loading must neither queue a write nor submit the surrounding ticket.
  await expect(saveGroup).toBeEnabled()
  await expect(group).toHaveValue('Client and service')
  expect(writes).toHaveLength(0)
  await group.press('Enter')
  await expect.poll(() => writes.length).toBe(1)
  expect(writes).toStrictEqual([['group', { name: 'Client and service', repos: ['web', 'api'] }]])
  await expect(group).toHaveValue('')
  await expect(title).toHaveValue('Keep this title')
  await page.setViewportSize({ width: 360, height: 600 })
  await useTheme(page, 'dark')
  const stored = form.getByRole('button', { name: /Client and service.*Workspace/ })
  await expect(stored).toBeVisible()
  await toggle.evaluate((el) => {
    el.scrollIntoView({ block: 'start' })
  })
  await captureDesign(page, 'ticket-saved-groups')
  expect(
    await form.evaluate((el) => {
      const body = el.querySelector('[data-editor-body]')
      return body && body.scrollWidth - body.clientWidth
    }),
  ).toBe(0)
  await expect(
    form.getByRole('button', { name: 'Forget group Client and service' }),
  ).toBeInViewport()
  await expect(form.getByRole('button', { name: 'Create 2 tickets' })).toBeInViewport()
  await group.fill('Client and service')
  await group.press('Enter')
  await expect(saveGroup).toBeDisabled()
  await expect(form.getByText('Choose a different group name.')).toBeVisible()
  await expect(form.getByRole('button', { name: 'Create 2 tickets' })).toBeEnabled()
  expect(writes).toHaveLength(1)
})
