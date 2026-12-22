// The browser intercepts every integration request. No discovery, command or credential
// lookup leaves the fixture.
import type { Locator, Page } from '@playwright/test'
import { box, captureDesign, expect, test, useTheme } from './fixtures'
import { choose } from './choose'

const base = '/api/integrations/mcp'
const server = {
  name: 'Docs',
  id: 'docs',
  enabled: false,
  url: 'https://docs.example/mcp',
  credential: 'MCP_DOCS',
  timeout_seconds: 25,
}
async function integrations(page: Page) {
  const posted: unknown[] = []
  let attempts = 0
  await page.route('**/api/integrations/**', (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === base && request.method() === 'GET') return route.fulfill({ json: [server] })
    if (path === '/api/integrations/atlassian')
      return route.fulfill({ json: { site: '', token_set: false, oauth: false } })
    if (request.method() !== 'POST') return route.abort()
    const data = request.postDataJSON() as Record<string, unknown>
    posted.push({ path, data })
    if (path === base) {
      if (++attempts === 1)
        return route.fulfill({ status: 409, json: { detail: 'Choose a different server name' } })
      return route.fulfill({ json: { ...server, id: 'new', ...data } })
    }
    if (path === base + '/docs/settings') return route.fulfill({ json: { ...server, ...data } })
    return route.abort()
  })
  return posted
}
async function fits(dialog: Locator) {
  const widths = await dialog.evaluate((el) => {
    const body = el.querySelector('[data-editor-body]')
    if (!body) throw new Error('Missing editor body')
    return [el.scrollWidth - el.clientWidth, body.scrollWidth - body.clientWidth]
  })
  expect(widths).toStrictEqual([0, 0])
}

test('MCP add is the header action and preserves its disabled preset across a refusal', async ({
  page,
  api,
}) => {
  const calls = await integrations(page)
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(api.url + '/agents?tab=mcp')
  await useTheme(page, 'dark')
  const add = page.getByRole('button', { name: 'Add server' })
  await expect(add).toBeVisible()
  expect(
    await add.evaluate((el) => el === document.getElementById('header-controls')?.lastElementChild),
  ).toBe(true)
  await add.click()
  const dialog = page.getByRole('dialog', { name: 'Add MCP server' })
  const name = dialog.getByRole('textbox', { name: 'Name' })
  await expect(name).toBeFocused()
  await expect(dialog.getByRole('spinbutton', { name: 'Request timeout in seconds' })).toHaveValue(
    '25',
  )
  await choose(dialog.getByRole('combobox', { name: 'Server preset' }), {
    label: 'Microsoft Learn',
  })
  await expect(name).toHaveValue('Microsoft Learn')
  const url = dialog.getByRole('textbox', { name: 'MCP server URL' })
  await expect(url).toHaveValue('https://learn.microsoft.com/api/mcp')
  await dialog.getByRole('switch', { name: 'Enable on save' }).click()
  await fits(dialog)
  await captureDesign(page, 'mcp-add')
  await page.setViewportSize({ width: 360, height: 600 })
  const save = dialog.getByRole('button', { name: 'Save disabled' })
  await expect(save).toBeInViewport()
  await save.click()
  await expect(dialog.getByRole('alert')).toBeInViewport()
  await expect(url).toHaveValue('https://learn.microsoft.com/api/mcp')
  await fits(dialog)
  await captureDesign(page, 'mcp-add-mobile')
  await name.fill('Reference')
  await save.click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('article', { name: 'Reference' })).toBeVisible()
  await expect(add).toBeFocused()
  expect(calls).toHaveLength(2)
  expect(calls[1]).toStrictEqual({
    path: base,
    data: {
      name: 'Reference',
      url: 'https://learn.microsoft.com/api/mcp',
      enabled: false,
      timeout_seconds: 25,
    },
  })
})

test('MCP edits keep the endpoint fixed and give focus back after Escape, Back and Save', async ({
  page,
  api,
}) => {
  const calls = await integrations(page)
  await page.setViewportSize({ width: 360, height: 600 })
  await page.goto(api.url + '/agents?tab=mcp')
  const edit = page.getByRole('button', { name: 'Edit Docs' })
  await edit.click()
  const dialog = page.getByRole('dialog', { name: 'Edit Docs' })
  const name = dialog.getByRole('textbox', { name: 'Name' })
  await expect(name).toBeFocused()
  await expect(dialog.getByText(server.url, { exact: true })).toBeVisible()
  await expect(dialog.getByRole('textbox')).toHaveCount(1)
  await name.fill('Discarded')
  await page.keyboard.press('Escape')
  await expect(edit).toBeFocused()
  await edit.click()
  await expect(name).toHaveValue('Docs')
  await page.goBack()
  await expect(edit).toBeFocused()
  expect(calls).toHaveLength(0)
  await edit.click()
  await name.fill('Guide')
  await dialog.getByRole('spinbutton', { name: 'Request timeout in seconds' }).fill('12')
  await fits(dialog)
  await captureDesign(page, 'mcp-edit-mobile')
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: 'Edit Guide' })).toBeFocused()
  expect(calls).toStrictEqual([
    { path: base + '/docs/settings', data: { name: 'Guide', timeout_seconds: 12, enabled: false } },
  ])
  await page.getByRole('button', { name: 'Remove Guide' }).click()
  const remove = page.getByRole('alertdialog', { name: 'Remove MCP server' })
  await expect(remove).toHaveAccessibleDescription(
    `Remove ${server.url} from Factory? Its separately stored credential is kept.`,
  )
  await remove.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByRole('button', { name: 'Remove Guide' })).toBeFocused()
  await expect(page.getByRole('article', { name: 'Guide' })).toBeVisible()
})

test('MCP JSON and Docker modes stay in the editor and do not send malformed settings', async ({
  api,
  page,
}) => {
  const calls = await integrations(page)
  await page.setViewportSize({ width: 320, height: 568 })
  await page.goto(api.url + '/agents?tab=mcp')
  await page.getByRole('button', { name: 'Add server' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add MCP server' })
  await dialog.getByText('Docker stdio', { exact: true }).click()
  await expect(dialog.getByRole('textbox', { name: 'Installed Docker image ID' })).toBeVisible()
  await fits(dialog)
  await dialog.getByText('JSON', { exact: true }).click()
  await dialog.getByRole('textbox', { name: 'Server configuration (JSON)' }).fill('{')
  await dialog.getByRole('button', { name: 'Save configuration' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Enter valid JSON.')
  await expect(dialog.getByRole('alert')).toBeInViewport()
  await fits(dialog)
  await page.goBack()
  await expect(dialog).toHaveCount(0)
  expect(calls).toHaveLength(0)
})

test('a pending Jira save stays single through Escape and Back and shows a late refusal', async ({
  page,
  api,
}) => {
  await integrations(page)
  const { promise, resolve }: PromiseWithResolvers<void> = Promise.withResolvers()
  let writes = 0
  await page.route('**/api/integrations/atlassian/site', async (route) => {
    writes++
    await promise
    return route.fulfill({ status: 409, json: { detail: 'Site changed on the host' } })
  })
  await page.goto(api.url + '/agents?tab=mcp')
  const open = page.getByRole('button', { name: 'Set Jira site' })
  await open.click()
  const dialog = page.getByRole('dialog', { name: 'Set Jira site' })
  try {
    await dialog.getByRole('textbox', { name: 'Jira site URL' }).fill('https://test.atlassian.net')
    const save = dialog.getByRole('button', { name: 'Save site' })
    await save.click()
    await expect(save).toBeDisabled()
    await page.keyboard.press('Escape')
    await expect(dialog).toBeVisible()
    await page.goBack()
    await expect(dialog).toHaveCount(0)
    await expect(open).toBeDisabled()
  } finally {
    resolve()
  }
  await expect(page.getByText('Site changed on the host')).toBeVisible()
  expect(writes).toBe(1)
  await open.click()
  await expect(dialog.getByRole('textbox', { name: 'Jira site URL' })).toHaveValue('')
  await expect(dialog.getByRole('alert')).toHaveCount(0)
})

test('manual setup shows its disclosure state and stays readable on a narrow screen', async ({
  api,
  page,
}) => {
  const posted = await integrations(page)
  await page.setViewportSize({ width: 360, height: 600 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto(api.url + '/agents?tab=mcp')
  await useTheme(page, 'light')
  const trigger = page.getByRole('button', { name: 'Manual API token setup' })
  const arrow = trigger.getByTestId('disclosure-chevron')
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect(arrow).toHaveAttribute('aria-hidden', 'true')
  await trigger.focus()
  await trigger.press('Enter')
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await expect(arrow).toHaveCSS('rotate', '90deg')
  await expect(arrow).toHaveCSS('transition-duration', '0s')
  const instructions = page.getByText(
    'Restart the board, reload this page and test the connection.',
  )
  await expect(instructions).toBeVisible()
  await trigger.evaluate((element) => {
    element.scrollIntoView({ block: 'start' })
  })
  expect(
    await trigger.evaluate((el) => {
      const area = el.closest('[data-scroller]')
      return area && area.scrollWidth - area.clientWidth
    }),
  ).toBe(0)
  await captureDesign(page, 'disclosure-setup-mobile')
  await trigger.press('Space')
  await expect(trigger).toBeFocused()
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect(arrow).toHaveCSS('rotate', 'none')
  await expect(instructions).toBeHidden()
  expect(posted).toHaveLength(0)
})

test('a long server name keeps its full confirmation and both actions on a short phone', async ({
  api,
  page,
}) => {
  await integrations(page)
  const url = server.url + '/' + 'endpoint'.repeat(90)
  await page.route('**/api/integrations/mcp', (route) =>
    route.fulfill({ json: [{ ...server, url }] }),
  )
  await page.setViewportSize({ width: 360, height: 540 })
  await page.goto(api.url + '/agents?tab=mcp')
  await page.getByRole('button', { name: 'Remove Docs' }).click()
  const prompt = page.getByRole('alertdialog', { name: 'Remove MCP server' })
  await expect(prompt).toHaveAccessibleDescription(
    `Remove ${url} from Factory? Its separately stored credential is kept.`,
  )
  await expect(prompt.getByRole('button', { name: 'Cancel' })).toBeFocused()
  await expect(prompt.getByRole('button', { name: 'Remove' })).toBeInViewport()
  expect(await prompt.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  const cancel = await box(prompt.getByRole('button', { name: 'Cancel' }))
  const remove = await box(prompt.getByRole('button', { name: 'Remove' }))
  expect(cancel.x + cancel.width).toBeLessThanOrEqual(remove.x)
  expect(
    await prompt.getByRole('heading', { name: 'Remove MCP server' }).evaluate((heading) => {
      const header = heading.parentElement
      return (
        header &&
        header.scrollHeight > header.clientHeight &&
        header.scrollWidth <= header.clientWidth
      )
    }),
  ).toBe(true)
  await captureDesign(page, 'long-confirmation')
  await page.keyboard.press('Escape')
  await expect(prompt).toHaveCount(0)
})
