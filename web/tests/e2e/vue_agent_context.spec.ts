// CF-1163 acceptance flow: the owner writes an agent's context on the Agents page, sees its count,
// is refused one too long and restores an earlier version, served by the server over the
// board sample with a writer registered through the roster API.

import type { Page } from '@playwright/test'
import { TIMEOUT, expect, test, toasts, drawnIn, type Served } from './fixtures'

const definitions = '/api/agent-definitions'

async function writer(served: Served, context?: string): Promise<void> {
  const result = await served.api('POST', definitions, {
    name: 'writer',
    runtime: 'claude',
    roles: ['spec'],
    context,
  })
  expect(result.status).toBe(200)
}

async function savedWriter(served: Served) {
  const result = await served.api('GET', definitions)
  expect(result.status).toBe(200)
  const { agents } = result.json as {
    agents: { name: string; context?: string; context_at?: number }[]
  }
  const agent = agents.find(({ name }) => name === 'writer')
  if (!agent) throw new Error('writer is missing from the roster')
  return agent
}

async function editWriter(page: Page) {
  await page.getByRole('link', { name: 'Agents', exact: true }).click()
  const card = page
    .getByRole('region', { name: /^Agents/ })
    .getByRole('listitem', { name: 'writer' })
  await card.waitFor({ timeout: TIMEOUT })
  await card.getByRole('button', { name: 'Edit writer' }).click()
  const form = page.getByRole('dialog', { name: 'Edit writer' })
  return { card, form, context: form.getByRole('textbox', { name: 'Context' }) }
}

// CF-1163-A1
test('e2e_an_agents_context_is_written_counted_and_kept', async ({ served, writesBoard }) => {
  await writer(served)
  const { card, form, context } = await editWriter(writesBoard)

  await context.fill('Keep each step small.')
  await expect(form.getByText('21 of 8,000 characters')).toBeVisible()
  await form.getByRole('button', { name: 'Save' }).click()

  await expect(toasts(writesBoard).getByText('Saved writer')).toBeVisible()
  await expect(card.getByText('Context: 21 characters, its next run receives it')).toBeVisible()
  expect(await savedWriter(served)).toMatchObject({
    name: 'writer',
    context: 'Keep each step small.',
  })
  await card.getByRole('button', { name: 'Edit writer' }).click()
  await expect(context).toHaveValue('Keep each step small.')
})

// CF-1163-A2
test('e2e_an_overlong_context_is_refused_on_the_page', async ({ served, writesBoard }) => {
  await writer(served)
  const { form, context } = await editWriter(writesBoard)
  const pasted = 'x'.repeat(8214)

  await context.fill(pasted)
  const count = form.getByText('8,214 of 8,000 characters, 214 over')
  expect(await drawnIn(count, 'destructive')).toBe(true)
  await form.getByRole('button', { name: 'Save' }).click()

  await expect(
    form.getByText("context is 8,214 characters; an agent's context holds at most 8,000"),
  ).toBeVisible()
  await expect(context).toHaveValue(pasted)
  await expect(context).toHaveAttribute('aria-invalid', 'true')
  expect((await savedWriter(served)).context).toBeUndefined()
})

// CF-1163-A3
test('e2e_a_context_version_is_restored_from_history', async ({ served, writesBoard }) => {
  await writer(served, 'First words.')
  const changed = await served.api('PATCH', definitions + '/writer', { context: 'Second words.' })
  expect(changed.status).toBe(200)
  const second = await savedWriter(served)
  const { form, context } = await editWriter(writesBoard)

  const history = form.getByText('History (1 earlier version)')
  await history.click()
  await expect(form.getByText(/· 12 characters/)).toBeVisible()
  await form.getByRole('button', { name: /^Restore the version of / }).click()

  await expect(form.getByText(/^Restored writer's context of/)).toBeInViewport()
  await expect(form.getByRole('button', { name: 'Undo' })).toBeVisible()
  await expect(context).toHaveValue('First words.')
  await expect(form.getByText(/· 13 characters/)).toBeVisible()
  expect(await savedWriter(served)).toMatchObject({
    context: 'First words.',
    context_history: [{ at: second.context_at, context: 'Second words.' }],
  })
  await form.getByRole('button', { name: 'Undo' }).click()
  await expect.poll(() => savedWriter(served)).toStrictEqual(second)
  await expect(context).toHaveValue('Second words.')
  await expect(form.getByRole('button', { name: 'Undo' })).toHaveCount(0)
})

// CF-1163-A7
test('e2e_the_context_preview_renders_markdown', async ({ served, writesBoard }) => {
  await writer(served)
  const { form, context } = await editWriter(writesBoard)
  const typed =
    '# Steps\n- one\n\n`cargo test`\n\n<script>window.ran = 1</script><img src=x onerror="window.ran = 2">'

  await context.fill(typed)
  await form.getByRole('tab', { name: 'Preview' }).click()
  const preview = form.getByRole('tabpanel', { name: 'Preview' })

  await expect(preview.getByRole('heading', { name: 'Steps' })).toBeVisible()
  await expect(preview.getByRole('listitem')).toHaveText('one')
  await expect(preview.getByRole('code')).toHaveText('cargo test')
  await expect(preview).toContainText('<script>window.ran = 1</script><img src=x onerror=')
  expect(await preview.evaluate((panel) => panel.querySelectorAll('script, img').length)).toBe(0)
  expect(await writesBoard.evaluate(() => (window as { ran?: number }).ran)).toBeUndefined()
  await expect(context).toBeHidden()

  await form.getByRole('tab', { name: 'Write' }).click()
  await expect(context).toHaveValue(typed)
  expect((await savedWriter(served)).context).toBeUndefined()
})
