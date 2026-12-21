import type { Page } from '@playwright/test'
import { captureDesign, expect, test, useTheme } from './fixtures'
import { choose } from './choose'

const source = 'https://github.com/northwind/inventory'
const row = {
  name: 'inventory',
  commit: 'b142bbe42cd9',
  gates: ['Ticket', 'Main'],
  environment_failed: false,
  dependencies: 'Setup completed',
  main_status: 'Passed',
  publishes: true,
  blockers: [],
}
async function readiness(page: Page) {
  await page.route('**/api/project-health', (route) =>
    route.fulfill({
      json: {
        repositories: [
          row,
          {
            ...row,
            name: 'orders-service',
            main_status: 'Unverified',
            dependencies: 'No check recorded',
            publishes: false,
          },
          {
            ...row,
            name: 'checkout',
            environment_failed: true,
            main_status: 'Failed',
            blockers: ['The setup command failed.'],
          },
        ],
        unavailable_agents: [],
        missing_credentials: [],
      },
    }),
  )
}

test('e2e_add_repository_opens_from_header_and_preserves_a_failed_clone_for_retry', async ({
  api,
  page,
}) => {
  await readiness(page)
  let reads = 0
  let clones = 0
  await page.route('**/api/git-providers', (route) => {
    reads++
    return route.fulfill({
      json: [{ id: 'acme', host: 'github', namespace: 'northwind', token_set: true }],
    })
  })
  await page.route('**/api/git-providers/acme/repositories', (route) =>
    route.fulfill({ json: [source] }),
  )
  await page.route('**/api/projects', (route) => {
    if (route.request().method() !== 'POST') return route.fulfill({ json: ['inventory'] })
    clones++
    expect(route.request().postDataJSON()).toStrictEqual({ provider: 'acme', origin: source })
    if (clones === 1) return route.fulfill({ status: 409, json: { detail: 'Clone unavailable' } })
    return route.fulfill({ json: { name: 'inventory' } })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(`${api.url}/repositories`)
  const add = page.getByRole('button', { name: 'Add repository', exact: true })
  await expect(page.getByRole('button', { name: 'Inspect inventory' })).toBeVisible()
  await useTheme(page, 'dark')
  expect(reads).toBe(0)
  expect(await add.evaluate((el) => el.closest('#header-controls') !== null)).toBe(true)
  await captureDesign(page, 'repositories')
  await add.click()
  const dialog = page.getByRole('dialog', { name: 'Add repository' })
  await choose(dialog.getByRole('combobox', { name: 'Git provider' }), 'acme')
  await choose(dialog.getByRole('combobox', { name: 'Repository', exact: true }), source)
  const clone = dialog.getByRole('button', { name: 'Clone and add' })
  await expect(clone).toBeEnabled()
  await expect(dialog.getByRole('combobox', { name: 'Repository', exact: true })).toContainText(
    'northwind/inventory',
  )
  await captureDesign(page, 'add-repository')
  await clone.click()
  await expect(dialog.getByRole('alert')).toHaveText('Clone unavailable')
  await expect(dialog.getByRole('combobox', { name: 'Repository', exact: true })).toHaveAttribute(
    'data-value',
    source,
  )
  await clone.click()
  await expect(dialog).toBeHidden()
  await expect(add).toBeFocused()
  expect(clones).toBe(2)
})

test('e2e_repository_settings_keep_the_draft_on_conflict_and_the_footer_in_view', async ({
  api,
  page,
}) => {
  await readiness(page)
  const config = '# team settings\n[checks]\ncommand = "pnpm test"'
  const fields = ['command', 'main', 'fast', 'setup', 'lint', 'build', 'test', 'review'].map(
    (key) => ({
      section: 'checks',
      group: '',
      key,
      description: 'Command run in the isolated checkout.',
      example: '"pnpm test"',
      kind: 'text, not empty',
      repeated: false,
    }),
  )
  await page.route('**/api/project-options', (route) => route.fulfill({ json: fields }))
  let writes = 0
  await page.route('**/api/projects/inventory/settings', (route) => {
    const settings = {
      origin: source,
      config,
      revision: 4,
      allow_override: false,
      override_keys: [],
      problem: '',
    }
    if (route.request().method() === 'GET') return route.fulfill({ json: settings })
    writes++
    expect(route.request().postDataJSON()).toStrictEqual({
      revision: 4,
      config: config.replace('pnpm test', 'pnpm lint'),
      allow_override: false,
    })
    if (writes === 1)
      return route.fulfill({
        status: 409,
        json: { detail: 'Stale settings. Reload the saved version.' },
      })
    return route.fulfill({ json: { ...settings, revision: 5 } })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(`${api.url}/repositories`)
  const edit = page.getByRole('button', { name: 'Repository settings for inventory' })
  await expect(edit).toBeVisible()
  await useTheme(page, 'dark')
  await edit.click()
  const dialog = page.getByRole('dialog', { name: 'Repository settings' })
  const command = dialog.getByRole('textbox', { name: 'Command', exact: true })
  const save = dialog.getByRole('button', { name: 'Save settings' })
  await expect(command).toHaveValue('pnpm test')
  await expect(save).toBeDisabled()
  await captureDesign(page, 'repository-settings')
  await command.fill('pnpm lint')
  await save.click()
  await expect(dialog.getByRole('alert')).toContainText('Stale settings')
  await expect(dialog.getByRole('alert')).toBeInViewport()
  await expect(command).toHaveValue('pnpm lint')
  await page.setViewportSize({ width: 390, height: 660 })
  await useTheme(page, 'light')
  await expect(save).toBeInViewport()
  await expect(dialog.getByRole('alert')).toBeInViewport()
  expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
  await dialog.getByRole('button', { name: 'Reload saved settings' }).click()
  await expect(command).toHaveValue('pnpm test')
  await captureDesign(page, 'repository-settings-mobile')
  await page.goBack()
  await expect(dialog).toBeHidden()
  await expect(edit).toBeFocused()
  await edit.click()
  await command.fill('pnpm lint')
  await save.click()
  await expect(dialog).toBeHidden()
  await expect(edit).toBeFocused()
  expect(writes).toBe(2)
})

test('e2e_first_provider_setup_replaces_the_repository_dialog_in_history', async ({
  api,
  page,
}) => {
  await readiness(page)
  await page.route('**/api/git-providers', (route) => route.fulfill({ json: [] }))
  await page.goto(`${api.url}/git-providers`)
  await expect(page.getByRole('button', { name: 'Add provider' })).toBeVisible()
  await page.goto(`${api.url}/repositories`)
  const add = page.getByRole('button', { name: 'Add repository' })
  await add.click()
  const dialog = page.getByRole('dialog', { name: 'Add repository' })
  await dialog.getByRole('link', { name: 'Set up a Git provider' }).click()
  await expect(page.getByRole('button', { name: 'Add provider' })).toBeVisible()
  await page.goBack()
  await expect(add).toBeVisible()
  await expect(dialog).toBeHidden()
  await page.goBack()
  await expect(page).toHaveURL(`${api.url}/git-providers`)
})
