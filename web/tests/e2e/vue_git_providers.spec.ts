// Provider traffic stays in Chromium. No tokens, account access or local vaults are needed.
import { box, captureDesign, contrast, expect, settle, test, useTheme } from './fixtures'

const github = {
  id: '1',
  host: 'github',
  namespace: 'northwind',
  token_set: false,
  revision: 'a'.repeat(64),
  repository_count: 0,
}

test('e2e_add_provider_from_the_header_and_return_to_the_list', async ({ api, page }) => {
  const providers = [
    github,
    { id: '2', host: 'gitlab', namespace: 'northwind/platform', token_set: true },
    { id: '3', host: 'azure', namespace: 'contoso', token_set: true },
  ]
  await page.route('**/api/git-providers', async (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: providers })
    expect(route.request().postDataJSON()).toStrictEqual({
      host: 'azure',
      namespace: 'fabrikam',
      token: 'fixture-only',
    })
    const created = { id: '4', host: 'azure', namespace: 'fabrikam', token_set: true }
    providers.push(created)
    return route.fulfill({ json: created })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(`${api.url}/git-providers`)
  const add = page.getByRole('button', { name: 'Add provider' })
  const list = page.getByRole('list', { name: 'Git providers' })
  await expect(list.getByRole('listitem')).toHaveCount(3)
  expect(await add.evaluate((el) => el.closest('#header-controls') !== null)).toBe(true)
  await expect(page.getByLabel('Personal access token')).toHaveCount(0)
  await useTheme(page, 'dark')
  await captureDesign(page, 'providers')
  await add.click()
  const dialog = page.getByRole('dialog', { name: 'Add provider' })
  await expect(dialog.getByLabel('Organization or username')).toBeFocused()
  const token = dialog.getByLabel('Personal access token')
  await token.fill('discard-me')
  const azure = dialog.getByRole('button', { name: 'Azure DevOps (VSTS)' })
  await azure.click()
  await expect(azure).toHaveAttribute('aria-pressed', 'true')
  await expect(token).toHaveValue('')
  await page.mouse.move(0, 0)
  await settle(page)
  expect(await contrast(azure)).toBeGreaterThanOrEqual(4.5)
  await captureDesign(page, 'add-provider')
  await token.fill('discard-on-escape')
  await page.keyboard.press('Escape')
  await expect(add).toBeFocused()
  await add.click()
  await expect(token).toHaveValue('')
  await azure.click()
  await dialog.getByLabel('Organization', { exact: true }).fill('fabrikam')
  await token.fill('fixture-only')
  await dialog.getByRole('button', { name: 'Verify and save' }).click()
  await expect(dialog).toBeHidden()
  await expect(
    list.getByRole('button', { name: 'Edit Azure DevOps (VSTS) fabrikam' }),
  ).toBeVisible()
  await expect(add).toBeFocused()
})

test('e2e_edit_provider_retries_without_reusing_a_secret_on_a_phone', async ({ api, page }) => {
  const provider = { ...github }
  let attempts = 0
  await page.route('**/api/git-providers', async (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [provider] })
    attempts += 1
    expect(route.request().postDataJSON()).toStrictEqual({
      host: provider.host,
      namespace: provider.namespace,
      replace_id: provider.id,
      revision: provider.revision,
      token: 'fixture-' + String(attempts),
    })
    if (attempts === 1) return route.fulfill({ status: 409, json: { detail: 'Access denied' } })
    provider.token_set = true
    return route.fulfill({ json: provider })
  })
  await page.setViewportSize({ width: 390, height: 660 })
  await page.goto(`${api.url}/git-providers`)
  const edit = page.getByRole('button', { name: 'Edit GitHub northwind' })
  await expect(edit).toBeVisible()
  await useTheme(page, 'light')
  await page.getByRole('button', { name: 'Add provider' }).click()
  const add = page.getByRole('dialog', { name: 'Add provider' })
  await expect(add).toBeVisible()
  await settle(page)
  expect(await contrast(add.getByRole('button', { name: 'GitHub' }))).toBeGreaterThanOrEqual(4.5)
  await captureDesign(page, 'add-provider-mobile')
  await page.goBack()
  await expect(add).toBeHidden()
  await expect(page).toHaveURL(`${api.url}/git-providers`)
  await edit.click()
  const dialog = page.getByRole('dialog', { name: 'Edit provider' })
  const token = dialog.getByLabel('Personal access token')
  const account = dialog.getByLabel('Organization or username')
  await expect(account).toBeFocused()
  await expect(account).toHaveValue('northwind')
  await expect(token).toHaveValue('')
  await captureDesign(page, 'edit-provider-mobile')
  await token.fill('fixture-1')
  await token.press('Enter')
  await expect(dialog.getByRole('alert')).toHaveText('Access denied')
  await expect(token).toHaveValue('')
  await expect(token).toBeFocused()
  await page.setViewportSize({ width: 320, height: 568 })
  await expect(dialog.getByRole('button', { name: 'Verify and save' })).toBeInViewport()
  expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
  await token.fill('fixture-2')
  await token.press('Enter')
  await expect(dialog).toBeHidden()
  await expect(edit).toBeFocused()
  await expect(page.getByRole('list', { name: 'Git providers' })).toContainText(
    'Personal access token',
  )
  expect(attempts).toBe(2)
})

test('e2e_provider_save_is_not_repeated_if_the_user_goes_back_while_checking', async ({
  api,
  page,
}) => {
  const { promise, resolve }: PromiseWithResolvers<void> = Promise.withResolvers()
  let writes = 0
  await page.route('**/api/git-providers', async (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [] })
    writes += 1
    await promise
    return route.fulfill({ status: 503, json: { detail: 'Credential store unavailable' } })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(`${api.url}/git-providers`)
  const add = page.getByRole('button', { name: 'Add provider' })
  await expect(page.getByText('No Git providers yet')).toBeVisible()
  await add.click()
  const dialog = page.getByRole('dialog', { name: 'Add provider' })
  const token = dialog.getByLabel('Personal access token')
  await dialog.getByLabel('Organization or username').fill('northwind')
  await token.fill('fake-secret')
  await token.press('Enter')
  try {
    await expect(dialog.getByRole('button', { name: 'Checking access…' })).toBeDisabled()
    await expect(token).toHaveValue('')
    await page.keyboard.press('Escape')
    await page.mouse.click(8, 8)
    await expect(dialog).toHaveAttribute('data-state', 'open')
    await page.goBack()
    await expect(dialog).toBeHidden()
    await expect(add).toBeDisabled()
  } finally {
    resolve()
  }
  await expect(page.getByText('Credential store unavailable')).toBeVisible()
  expect(writes).toBe(1)
  await add.click()
  await expect(token).toHaveValue('')
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await expect(dialog.getByLabel('Organization or username')).toBeFocused()
  // A click waits for the opening dialog to be stable before the outside pointer event.
  await token.click()
  await token.fill('discard-on-backdrop')
  await page.mouse.click(8, 8)
  await expect(add).toBeFocused()
  await add.click()
  await expect(token).toHaveValue('')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(add).toBeFocused()
})

test('saved access survives a failed provider refresh and retry only reads', async ({
  api,
  page,
}) => {
  let writes = 0
  let retryRead = false
  let refreshes = 0
  const updated = { ...github, token_set: true }
  await page.route('**/api/git-providers', async (route) => {
    if (route.request().method() === 'POST') {
      writes++
      return route.fulfill({ json: updated })
    }
    if (!writes) return route.fulfill({ json: [github] })
    if (!retryRead) return route.fulfill({ status: 503, json: { detail: 'Offline' } })
    refreshes++
    return route.fulfill({ json: [updated] })
  })
  await page.setViewportSize({ width: 320, height: 520 })
  await page.goto(`${api.url}/git-providers`)
  const edit = page.getByRole('button', { name: 'Edit GitHub northwind' })
  await edit.click()
  const token = page.getByLabel('Personal access token')
  await token.fill('fixture-only')
  await token.press('Enter')
  await expect(page.getByText(/northwind saved/)).toBeVisible()
  const alert = page.getByRole('alert')
  await expect(alert).toBeVisible()
  const list = page.getByRole('list', { name: 'Git providers' })
  await expect(list).toContainText('Personal access token')
  await expect(edit).toBeFocused()
  await expect(edit).toBeDisabled()
  await edit.press('Enter')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  const retry = alert.getByRole('button', { name: 'Read again' })
  await expect(retry).toBeInViewport({ ratio: 1 })
  const description = await box(alert.getByText('Unable to load providers.'))
  expect((await box(retry)).y).toBeGreaterThanOrEqual(description.y + description.height)
  await captureDesign(page, 'providers-read-again')
  await page.setViewportSize({ width: 1024, height: 660 })
  const title = await box(alert.getByText('Showing the last successful read'))
  expect((await box(retry)).x).toBeGreaterThanOrEqual(title.x + title.width)
  await captureDesign(page, 'providers-read-again-wide')
  retryRead = true
  await retry.click()
  await expect(edit).toBeEnabled()
  await expect(alert).toHaveCount(0)
  await edit.click()
  await expect(page.getByLabel('Organization or username')).toBeFocused()
  await expect(token).toHaveValue('')
  await page.keyboard.press('Escape')
  await expect(edit).toBeFocused()
  expect({ refreshes, writes }).toStrictEqual({ refreshes: 1, writes: 1 })
})

test('edit a provider account without replacing access or moving linked repositories', async ({
  api,
  page,
}) => {
  let unused = { ...github, token_set: true }
  const linked = { ...unused, id: '2', host: 'azure', namespace: 'fabrikam', repository_count: 1 }
  let writes = 0
  await page.route('**/api/git-providers', async (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [unused, linked] })
    expect(route.request().method()).toBe('POST')
    expect(route.request().postDataJSON()).toStrictEqual({
      host: 'github',
      namespace: 'northstar',
      replace_id: '1',
      revision: github.revision,
      token: null,
    })
    writes++
    unused = { ...unused, namespace: 'northstar', revision: 'b'.repeat(64) }
    return route.fulfill({ json: unused })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(`${api.url}/git-providers`)
  const edit = page.getByRole('button', { name: 'Edit GitHub northwind' })
  await expect(edit).toBeVisible()
  await useTheme(page, 'dark')
  await edit.click()
  const dialog = page.getByRole('dialog', { name: 'Edit provider' })
  const name = dialog.getByLabel('Organization or username')
  await expect(name).toBeFocused()
  const submit = dialog.getByRole('button', { name: 'Verify and save' })
  await expect(submit).toBeDisabled()
  await name.fill('northstar')
  await expect(submit).toBeEnabled()
  await expect(dialog.getByText(/keep the saved token/)).toBeVisible()
  await captureDesign(page, 'provider-account')
  await name.press('Enter')
  await expect(dialog).toBeHidden()
  const changed = page.getByRole('button', { name: 'Edit GitHub northstar' })
  await expect(changed).toBeFocused()
  await changed.press('Enter')
  await expect(name).toHaveValue('northstar')
  await dialog.getByLabel('Personal access token').fill('discard-this')
  await dialog.getByRole('button', { name: 'GitLab' }).click()
  await expect(dialog.getByLabel('Group or subgroup path')).toHaveValue('')
  await expect(dialog.getByLabel('Personal access token')).toHaveValue('')
  await expect(submit).toBeDisabled()
  await captureDesign(page, 'provider-change-service')
  await page.keyboard.press('Escape')
  await expect(changed).toBeFocused()
  await page.getByRole('button', { name: /Edit Azure DevOps/ }).click()
  await expect(dialog.getByText(/1 linked repository/)).toBeVisible()
  await expect(name).toHaveCount(0)
  await expect(dialog.getByLabel('Personal access token')).toBeFocused()
  await expect(dialog.getByLabel('Personal access token')).toHaveValue('')
  await captureDesign(page, 'provider-linked')
  await page.keyboard.press('Escape')
  expect(writes).toBe(1)
})
