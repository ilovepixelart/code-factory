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

test('new ticket is usable while readiness is still checking', async ({ api, page }) => {
  const scan: PromiseWithResolvers<void> = Promise.withResolvers()
  await page.route('**/api/projects', (route) => route.fulfill({ json: ['inventory'] }))
  await page.route('**/api/project-groups', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/repositories/*/templates/*', (route) =>
    route.fulfill({ json: { text: '' } }),
  )
  await page.route('**/api/repository-sources', (route) =>
    route.fulfill({ json: { inventory: null } }),
  )
  await page.route('**/api/project-health', async (route) => {
    await scan.promise
    await route.fulfill({ json: { repositories: [row], unavailable_agents: [] } })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(api.url + '/repositories')
  const list = page.getByRole('list', { name: 'Repositories', includeHidden: true })
  const dialog = page.getByRole('dialog', { name: 'New ticket' })
  try {
    await expect(list).toContainText('Checking readiness')
    await list.getByRole('button', { name: 'New ticket for inventory' }).click()
    await expect(dialog.getByLabel('Repositories', { exact: true })).toContainText('inventory')
  } finally {
    scan.resolve()
  }
  await expect(list).toContainText('Passed')
  await expect(dialog).toBeVisible()
})

test('inspect recovers a failed check across reloads and retry is explicit', async ({
  api,
  page,
}) => {
  let writes = 0
  await readiness(page)
  await page.route('**/api/repositories/checkout/setup-report', (route) =>
    route.fulfill({
      json: {
        commit: row.commit,
        main_check: true,
        ticket_check: true,
        latest_check_id: 23,
        projects: [],
        ci: [],
        skills: 0,
        setup: false,
        containment: 'srt',
        ships: true,
      },
    }),
  )
  await page.route('**/api/repositories/checkout/setup-checks/23', (route) =>
    route.fulfill({
      json: {
        id: 23,
        commit: row.commit,
        state: 'finished',
        verdict: 'failed',
        diagnostic: 'Missing dependency · ' + 'x'.repeat(140),
      },
    }),
  )
  await page.route('**/api/repositories/checkout/setup-checks', (route) => {
    expect(route.request().method()).toBe('POST')
    writes++
    return route.fulfill({ json: { id: 24, commit: row.commit, state: 'queued', verdict: null } })
  })
  await page.route('**/api/repositories/checkout/setup-checks/24', (route) =>
    route.fulfill({ json: { id: 24, commit: row.commit, state: 'finished', verdict: 'passed' } }),
  )
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(api.url + '/repositories')
  await useTheme(page, 'dark')
  await expect(page.getByText('Environment failed', { exact: true })).toBeVisible()
  const inspect = page.getByRole('button', { name: 'Inspect checkout' })
  await inspect.click()
  const log = page.getByLabel('Check log excerpt')
  await expect(log).toContainText('Missing dependency')
  await log.scrollIntoViewIfNeeded()
  await captureDesign(page, 'readiness-failed')
  await page.setViewportSize({ width: 390, height: 710 })
  await page.reload()
  await inspect.click()
  await expect(log).toBeVisible()
  expect(await log.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  expect(writes).toBe(0)
  await page.getByRole('button', { name: 'Retry checkout checks' }).click()
  await expect(page.getByLabel('Repository setup result')).toContainText('passed')
  await expect(log).toHaveCount(0)
  expect(writes).toBe(1)
})

test('checking access is opt-in and a provider link opens only its tracked clones', async ({
  api,
  page,
}) => {
  const provider = {
    id: 'north',
    host: 'github',
    namespace: 'northwind',
    token_set: true,
    repository_count: 2,
    revision: 'a'.repeat(64),
  }
  let reads = 0
  await readiness(page)
  await page.route('**/api/git-providers', (route) => route.fulfill({ json: [provider] }))
  await page.route('**/api/repository-sources', (route) =>
    route.fulfill({
      json: { inventory: 'north', 'orders-service': null, checkout: 'east' },
    }),
  )
  await page.route('**/api/git-providers/north/access', (route) => {
    expect(route.request().method()).toBe('GET')
    reads++
    return reads === 1
      ? route.fulfill({ status: 503, json: { detail: 'private-error-canary' } })
      : route.fulfill({ json: { revision: provider.revision, visible: 1, linked_visible: 1 } })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(api.url + '/git-providers')
  await useTheme(page, 'dark')
  const button = page.getByRole('button', { name: 'Check connection for GitHub northwind' })
  await expect(button).toBeVisible()
  expect(reads).toBe(0)
  await button.click()
  await expect(page.getByText(/Could not list repositories/)).toBeVisible()
  await expect(page.getByText('private-error-canary')).toHaveCount(0)
  await button.click()
  await expect(page.getByText('1 repository visible')).toBeVisible()
  await expect(page.getByText(/Saved links found · 1 of 2/)).toBeVisible()
  await expect(page.getByText(/Review read access/)).toBeVisible()
  await expect(page.getByText(/Last checked/)).toBeVisible()
  await captureDesign(page, 'provider-checked')
  await page.getByRole('link', { name: '2 linked repositories for GitHub northwind' }).click()
  await expect(page).toHaveURL(api.url + '/repositories?provider=north')
  await expect(page.getByText(/1 tracked on this Factory/)).toBeVisible()
  const list = page.getByRole('list', { name: 'Repositories' })
  await expect(list.getByRole('listitem')).toHaveCount(1)
  await expect(list.getByText('Managed clone')).toBeVisible()
  await captureDesign(page, 'provider-filtered')
  await page.getByRole('link', { name: 'View all repositories' }).click()
  await expect(list.getByRole('listitem')).toHaveCount(3)
  await expect(list.getByText('Local checkout')).toBeVisible()
  expect(reads).toBe(2)
})

test('provider shortcut opens once and the new checkout starts a multi-repository draft', async ({
  api,
  page,
}) => {
  let clones = 0
  await readiness(page)
  await page.route('**/api/git-providers', (route) =>
    route.fulfill({
      json: [
        { id: 'other', host: 'gitlab', namespace: 'ops', token_set: true, repository_count: 0 },
        {
          id: 'north',
          host: 'github',
          namespace: 'northwind',
          token_set: false,
          repository_count: 0,
        },
      ],
    }),
  )
  await page.route('**/api/git-providers/north/repositories', (route) =>
    route.fulfill({ json: [source] }),
  )
  await page.route('**/api/projects', (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({ json: ['orders-service', 'inventory'] })
    clones++
    expect(route.request().postDataJSON()).toStrictEqual({ provider: 'north', origin: source })
    return route.fulfill({ json: { name: 'inventory' } })
  })
  await page.route('**/api/project-groups', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/repositories/*/templates/*', (route) =>
    route.fulfill({ json: { text: '' } }),
  )
  await page.setViewportSize({ width: 390, height: 710 })
  await page.goto(api.url + '/git-providers')
  const shortcut = page.getByRole('link', { name: 'Add repository from GitHub northwind' })
  await expect(shortcut).toBeVisible()
  await captureDesign(page, 'handoff-providers-mobile')
  await shortcut.click()
  const dialog = page.getByRole('dialog', { name: 'Add repository' })
  const picker = dialog.getByRole('button', { name: 'Repository', exact: true })
  await expect(picker).toBeEnabled()
  await expect(dialog.getByRole('combobox', { name: 'Git provider' })).toContainText('northwind')
  await page.goBack()
  await expect(dialog).toBeHidden()
  await expect(page).toHaveURL(api.url + '/repositories')
  await page.reload()
  await expect(page.getByRole('button', { name: 'Inspect inventory' })).toBeVisible()
  await expect(dialog).toBeHidden()
  await page.goBack()
  await shortcut.click()
  await choose(picker, source)
  expect(clones).toBe(0)
  await dialog.getByRole('button', { name: 'Clone and add' }).click()
  await expect(dialog).toBeHidden()
  const added = page
    .getByRole('list', { name: 'Repositories' })
    .getByRole('listitem')
    .filter({ hasText: 'Just added' })
  await expect(added).toContainText('Just added')
  await expect(
    added.getByRole('button', { name: 'Repository settings for inventory' }),
  ).toBeVisible()
  await captureDesign(page, 'handoff-added-mobile')
  await added.getByRole('button', { name: 'New ticket for inventory' }).click()
  const ticket = page.getByRole('dialog', { name: 'New ticket' })
  const repositories = ticket.getByLabel('Repositories', { exact: true })
  await expect(repositories).toContainText('inventory')
  await repositories.click()
  await page.getByRole('option', { name: 'orders-service', exact: true }).click()
  await page.keyboard.press('Escape')
  await expect(repositories).toContainText('inventory, orders-service')
  await expect(ticket.getByRole('button', { name: 'Create 2 tickets' })).toBeVisible()
  expect(clones).toBe(1)
})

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
  await choose(dialog.getByRole('button', { name: 'Repository', exact: true }), source)
  const clone = dialog.getByRole('button', { name: 'Clone and add' })
  await expect(clone).toBeEnabled()
  await expect(dialog.getByRole('button', { name: 'Repository', exact: true })).toContainText(
    'northwind/inventory',
  )
  await captureDesign(page, 'add-repository')
  await clone.click()
  await expect(dialog.getByRole('alert')).toHaveText('Clone unavailable')
  await expect(dialog.getByRole('button', { name: 'Repository', exact: true })).toHaveAttribute(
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

test('e2e_search_the_whole_provider_catalog_without_submitting_the_clone_form', async ({
  api,
  page,
}) => {
  const failures: string[] = []
  page.on('pageerror', (error) => failures.push(error.message))
  const repositories = Array.from({ length: 1000 }, (_, index) => source + '-' + String(index))
  const last = 'https://github.com/northwind/last-repository'
  const nested = 'northwind/very-long-repository-name-that-wraps-inside-a-narrow-catalog'
  repositories[1] = 'https://github.com/' + nested
  repositories.push(last)
  const clones: unknown[] = []
  await page.route('**/api/git-providers', (route) =>
    route.fulfill({
      json: [{ id: 'acme', host: 'github', namespace: 'northwind', token_set: true }],
    }),
  )
  await page.route('**/api/git-providers/acme/repositories', (route) =>
    route.fulfill({ json: repositories }),
  )
  await page.route('**/api/projects', (route) => {
    if (route.request().method() !== 'POST') return route.fulfill({ json: ['inventory'] })
    clones.push(route.request().postDataJSON())
    return route.fulfill({ json: { name: 'last-repository' } })
  })
  await page.setViewportSize({ width: 360, height: 600 })
  await page.goto(`${api.url}/repositories`)
  await page.getByRole('button', { name: 'Add repository', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Add repository' })
  await choose(dialog.getByRole('combobox', { name: 'Git provider' }), 'acme')
  const picker = dialog.getByRole('button', { name: 'Repository', exact: true })
  await expect(picker).toBeEnabled()
  await expect(dialog.getByLabel('Filter repositories')).toHaveCount(0)
  // Counting after opening misses a full list mounted briefly before the popover is positioned.
  const observe = await page.evaluateHandle(() => {
    const seen = new Set<Element>()
    const observer = new MutationObserver((records) => {
      for (const record of records) {
        for (const node of record.addedNodes) {
          if (!(node instanceof Element)) continue
          if (node.matches('[role="option"]')) seen.add(node)
          node.querySelectorAll('[role="option"]').forEach((option) => seen.add(option))
        }
      }
    })
    observer.observe(document.body, { childList: true, subtree: true })
    return () => {
      observer.disconnect()
      return seen.size
    }
  })
  await picker.press('Enter')
  const search = page.getByRole('combobox', { name: 'Search repositories' })
  await expect(search).toBeFocused()
  const results = page.getByRole('listbox', { name: 'Available repositories' })
  const options = results.getByRole('option')
  await expect(
    results.getByRole('option', { name: 'northwind/inventory-0', exact: true }),
  ).toHaveAttribute('aria-setsize', String(repositories.length))
  expect(await options.count()).toBeLessThan(50)
  expect(await observe.evaluate((finish) => finish())).toBeLessThan(100)
  const long = results.getByRole('option', { name: nested, exact: true })
  const next = results.getByRole('option', { name: 'northwind/inventory-2', exact: true })
  await expect(long).toBeInViewport()
  await expect
    .poll(
      async () =>
        (await next.evaluate((el) => el.getBoundingClientRect().top)) -
        (await long.evaluate((el) => el.getBoundingClientRect().bottom)),
    )
    .toBeGreaterThanOrEqual(-1)
  await captureDesign(page, 'repository-catalog-mobile')
  await search.press('End')
  await expect(results.getByRole('option', { name: 'northwind/last-repository' })).toBeInViewport()
  await search.fill('MISSING')
  await expect(results.getByText('Try a different repository name.')).toBeVisible()
  await search.press('Escape')
  await expect(picker).toBeFocused()
  await picker.press('ArrowDown')
  await expect(search).toBeFocused()
  await expect(search).toHaveValue('')
  await search.fill(' LAST-REPO ')
  await expect(options).toHaveCount(1)
  await expect(options).toHaveText('northwind/last-repository')
  await search.press('ArrowDown')
  await search.press('Enter')
  await expect(picker).toHaveAttribute('data-value', last)
  await expect(dialog).toContainText(last)
  expect(clones).toStrictEqual([])
  await dialog.getByRole('button', { name: 'Clone and add' }).click()
  await expect(dialog).toBeHidden()
  expect(clones).toStrictEqual([{ provider: 'acme', origin: last }])
  expect(failures).toStrictEqual([])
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
