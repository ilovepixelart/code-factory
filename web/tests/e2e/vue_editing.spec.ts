import { choose } from './choose'
// CF-225 acceptance flows: editing a ticket in the Vue panel and on its page, served by the
// server over the writes sample state.

import { mkdirSync } from 'node:fs'
import type { Locator, Page, Route } from '@playwright/test'
import { TIMEOUT, card, expect, git, seedInbox, test, toasts, addLabels } from './fixtures'

function panel(page: Page, id: string): Locator {
  return page.getByRole('form', { name: `Edit ticket ${id}` })
}

test('e2e_the_panel_saves_each_field', async ({ served, writesBoard }) => {
  await card(writesBoard, 'CF-2').getByRole('link', { name: 'A bug in flight' }).click()
  const form = panel(writesBoard, 'CF-2')
  await form.waitFor({ timeout: TIMEOUT })
  const header = await writesBoard
    .getByRole('dialog')
    .getByRole('heading', { level: 2 })
    .innerText()
  const title = form.getByRole('textbox', { name: 'Title' })
  await title.fill('Renamed in the panel')
  await title.press('Tab')
  await expect
    .poll(() => served.fields('CF-2'), { timeout: TIMEOUT })
    .toMatchObject({ title: 'Renamed in the panel' })
  await form.getByRole('button', { name: 'Priority', exact: true }).click()
  await choose(form.getByRole('combobox', { name: 'Priority', exact: true }), 'low')
  await expect
    .poll(() => served.fields('CF-2'), { timeout: TIMEOUT })
    .toMatchObject({ priority: 'low' })
  await form.getByRole('button', { name: 'Labels', exact: true }).click()
  await addLabels(form, 'x', 'y')
  await expect
    .poll(() => served.fields('CF-2'), { timeout: TIMEOUT })
    .toMatchObject({ labels: 'ui, agents, x, y' })
  await expect(form.getByText('Saved', { exact: true })).toBeVisible()
  await writesBoard.getByRole('dialog').getByRole('link', { name: 'Open as page' }).click()
  await writesBoard.getByRole('navigation', { name: 'Breadcrumb' }).waitFor({ timeout: TIMEOUT })

  expect(header.split(/\s+/).filter(Boolean)).toStrictEqual(['sample', '/', 'CF-2'])
  expect(writesBoard.url().endsWith('/tickets/sample/CF-2')).toBe(true)
})

test('e2e_a_refused_field_is_not_saved', async ({ served, writesBoard }) => {
  const before = await served.fields('CF-1')
  await card(writesBoard, 'CF-1').getByRole('link', { name: 'Specs written' }).click()
  const form = panel(writesBoard, 'CF-1')
  await form.getByRole('button', { name: 'Stage', exact: true }).click()
  await choose(form.getByRole('combobox', { name: 'Stage', exact: true }), 'review')
  await toasts(writesBoard)
    .getByText('CF-1 moves one column at a time: Build is next')
    .waitFor({ timeout: TIMEOUT })

  await expect(form.getByText('Not saved', { exact: true })).toBeVisible()
  expect((await served.fields('CF-1')).stage).toBe(before.stage)
  expect(writesBoard.url().endsWith('/tickets')).toBe(true)
})

// CF-1201-R3: a refused Caused by shows the board's reason under it and keeps its text.
test('e2e_a_refused_caused_by_shows_its_reason_under_it', async ({ served, writesBoard }) => {
  await writesBoard.goto(`${served.url}/tickets/sample/CF-2`)
  const form = panel(writesBoard, 'CF-2')
  await form.getByRole('button', { name: 'Caused by', exact: true }).click()
  const caused = form.getByRole('textbox', { name: 'Caused by', exact: true })
  await caused.fill('CF-9999')
  await caused.press('Tab')

  await expect(form.getByRole('alert').getByText('no ticket CF-9999')).toBeVisible()
  await expect(caused).toHaveValue('CF-9999')
  await expect(form.getByText('Not saved', { exact: true })).toBeVisible()
  expect((await served.fields('CF-2')).caused_by ?? '').toBe('')
})

// CF-1359-R3: a Branch no branch has is refused under the field, which keeps its text.
test('e2e_a_branch_no_branch_has_is_refused_under_the_field', async ({ served, writesBoard }) => {
  const root = test.info().outputPath('sample')
  mkdirSync(root, { recursive: true })
  git(root, 'init', '-b', 'main')
  served.command(['halt'])
  served.command(['track', root])
  await writesBoard.goto(`${served.url}/tickets/sample/CF-2`)
  const form = panel(writesBoard, 'SAM-2')
  await form.getByRole('button', { name: 'Branch', exact: true }).click()
  const branch = form.getByRole('textbox', { name: 'Branch', exact: true })
  await branch.fill('feat/not-made-yet')
  await branch.press('Tab')

  await expect(
    form.getByRole('alert').getByText('no branch feat/not-made-yet exists'),
  ).toBeVisible()
  await expect(branch).toHaveValue('feat/not-made-yet')
  await expect(form.getByText('Not saved', { exact: true })).toBeVisible()
  expect((await served.fields('CF-2')).branch).toBe('ticket/cf-2')
})

test('e2e_comments_and_answers_are_added', async ({ served, writesBoard }) => {
  seedInbox(served, { ticket: 'CF-1', question: { text: 'Which size?' } })
  await writesBoard.goto(`${served.url}/tickets/sample/CF-1`)
  const page = panel(writesBoard, 'CF-1')
  await page.waitFor({ timeout: TIMEOUT })
  const comment = page.getByRole('textbox', { name: 'New comment' })
  await comment.fill('Ship it')
  await page.getByRole('button', { name: 'Send comment' }).click()
  await page.getByText('You commented').waitFor({ timeout: TIMEOUT })
  await page.getByRole('textbox', { name: 'Answer to Which size?' }).fill('large')
  await page.getByRole('button', { name: 'Answer', exact: true }).click()
  await page.getByText('You answered', { exact: true }).waitFor({ timeout: TIMEOUT })
  const answer = page.getByRole('textbox', { name: 'Answer to Which size?' })
  await expect(answer).toBeHidden()
  await page.getByRole('button', { name: 'Change answer', exact: true }).click()
  await expect(answer).toHaveValue('large')
  await page
    .getByRole('list', { name: 'Open questions' })
    .getByRole('button', { name: 'Cancel' })
    .click()
  await expect(answer).toBeHidden()
  await expect(comment).toHaveValue('')
  expect((await served.api('GET', '/api/tickets/sample/CF-1')).json).toMatchObject({
    questions: expect.arrayContaining([
      expect.objectContaining({ text: 'Which size?', answer: 'large' }),
    ]),
  })
})

// Historical test ID. The UI now offers only archive or restore, never delete.
test('e2e_the_footer_archives_and_deletes', async ({ served, writesBoard }) => {
  await card(writesBoard, 'CF-2').getByRole('link', { name: 'A bug in flight' }).click()
  const form = panel(writesBoard, 'CF-2')
  await form.getByRole('button', { name: 'Archive' }).click()
  await toasts(writesBoard).getByText('Archived CF-2').waitFor({ timeout: TIMEOUT })
  await form.waitFor({ state: 'hidden', timeout: TIMEOUT })
  const archived = await served.fields('CF-2')

  await writesBoard.goto(`${served.url}/tickets/sample/CF-3`)
  const page = panel(writesBoard, 'CF-3')
  expect(archived.archived).toBe(true)
  await expect(page.getByRole('button', { name: 'Archive' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Delete' })).toHaveCount(0)
})

test('e2e_a_delete_says_it_can_be_undone_and_the_undo_brings_the_ticket_back', async ({
  served,
  writesBoard,
}) => {
  const path = '/api/tickets/sample/CF-3'
  const before = await served.fields('CF-3')
  const deleted = await served.api('DELETE', path)
  expect(deleted.status).toBe(200)
  const { undo } = deleted.json as { undo: string }
  expect(undo).toBeTruthy()
  expect((await served.api('GET', path)).status).toBe(404)
  expect((await served.api('POST', '/api/undo/' + undo)).status).toBe(200)
  await writesBoard.goto(served.url + '/tickets/sample/CF-3')
  await expect(panel(writesBoard, 'CF-3')).toBeVisible()
  expect(await served.fields('CF-3')).toMatchObject({ title: before.title, branch: before.branch })
})

test('e2e_typing_survives_another_field_saving', async ({ served, writesBoard }) => {
  const held: Route[] = []
  await card(writesBoard, 'CF-2').getByRole('link', { name: 'A bug in flight' }).click()
  const form = panel(writesBoard, 'CF-2')
  await form.waitFor({ timeout: TIMEOUT })
  await writesBoard.route('**/api/tickets/sample/CF-2', async (route) => {
    if (route.request().method() === 'PATCH') held.push(route)
    else await route.continue()
  })
  await form.getByRole('button', { name: 'Priority', exact: true }).click()
  await choose(form.getByRole('combobox', { name: 'Priority', exact: true }), 'low')
  await expect.poll(() => held.length).toBeGreaterThan(0)
  await form.getByRole('button', { name: 'Labels', exact: true }).click()
  await form.getByRole('textbox', { name: 'Labels', exact: true }).fill('typed meanwhile')
  // The save ends by reading the ticket again: the field must survive that read.
  const reread = writesBoard.waitForResponse(
    (r) => r.url().endsWith('/api/tickets/sample/CF-2') && r.request().method() === 'GET',
    { timeout: TIMEOUT },
  )
  await held[0]?.continue()
  await writesBoard.unroute('**/api/tickets/sample/CF-2')
  await form.getByText('Saved', { exact: true }).waitFor({ timeout: TIMEOUT })
  await (await reread).finished()

  await expect(form.getByRole('textbox', { name: 'Labels', exact: true })).toHaveValue(
    'typed meanwhile',
  )
  expect((await served.fields('CF-2')).priority).toBe('low')
})

// CF-255: a save from the form carries the field changed there, not stale copies of the rest.
test('e2e_a_save_keeps_changes_made_elsewhere', async ({ served, writesBoard }) => {
  await card(writesBoard, 'CF-2').getByRole('link', { name: 'A bug in flight' }).click()
  const form = panel(writesBoard, 'CF-2')
  await form.waitFor({ timeout: TIMEOUT })
  const path = '/api/tickets/sample/CF-2'
  const answer = await served.api('PATCH', path, { assignee: 'another owner' })
  expect(answer.status).toBe(200)
  const title = form.getByRole('textbox', { name: 'Title' })
  await title.fill('Renamed in the panel')
  await title.press('Tab')
  await expect
    .poll(() => served.fields('CF-2'), { timeout: TIMEOUT })
    .toMatchObject({ title: 'Renamed in the panel' })
  const again = await served.api('PATCH', path, { title: 'Renamed elsewhere' })
  expect(again.status).toBe(200)
  await form.getByRole('button', { name: 'Labels', exact: true }).click()
  await addLabels(form, 'x')
  await expect
    .poll(() => served.fields('CF-2'))
    .toMatchObject({
      labels: 'ui, agents, x',
      assignee: 'another owner',
      title: 'Renamed elsewhere',
    })
})
