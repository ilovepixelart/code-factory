import { boardLoaded, box, captureDesign, cards, expect, test, useTheme } from './fixtures'

test('e2e_saved_view_opens_the_same_cards', async ({ served, page }) => {
  const query = 'type=bug&type=feature&label=ui&future=kept'
  await page.goto(`${served.url}/tickets?${query}`)
  await boardLoaded(page)
  const identities = () =>
    cards(page).evaluateAll((elements) =>
      elements.map(
        (element) =>
          `${element.getAttribute('data-repository') ?? ''}/${element.getAttribute('data-ticket') ?? ''}`,
      ),
    )
  const original = await identities()
  expect(original.length).toBeGreaterThan(0)
  const filter = page.getByRole('list', { name: 'Saved views', exact: true })
  const trigger = page.getByRole('button', { name: 'Views', exact: true })
  await trigger.click()
  await page.getByLabel('View name', { exact: true }).fill('QA / Triage')
  await page.getByRole('button', { name: 'Save view', exact: true }).click()
  await expect(filter.getByRole('link', { name: 'QA / Triage', exact: true })).toBeVisible()
  await page.goto(`${served.url}/tickets`)
  await boardLoaded(page)
  await trigger.click()
  await filter.getByRole('link', { name: 'QA / Triage', exact: true }).click()
  await expect(page).toHaveURL(`${served.url}/tickets?${query}`)
  await expect.poll(identities).toStrictEqual(original)
  await page.goto(`${served.url}/tickets`)
  await boardLoaded(page)
  await page.keyboard.press('Control+k')
  await page.getByRole('combobox', { name: 'Search commands' }).fill('QA / Triage')
  await page.getByRole('option').filter({ hasText: 'QA / Triage' }).click()
  await expect(page).toHaveURL(`${served.url}/tickets?${query}`)
  await expect.poll(identities).toStrictEqual(original)
  await trigger.click()
  const remove = filter.getByRole('button', { name: 'Delete view QA / Triage', exact: true })
  const writes: string[] = []
  page.on('request', (request) => {
    if (request.method() === 'DELETE') writes.push(request.url())
  })
  await remove.click()
  const confirm = page.getByRole('alertdialog', { name: 'Delete saved view' })
  const cancel = confirm.getByRole('button', { name: 'Cancel' })
  await expect(cancel).toBeFocused()
  await captureDesign(page, 'saved-views-confirm')
  await expect(confirm).toContainText('QA / Triage')
  await expect(confirm).not.toContainText('Undo')
  await cancel.click()
  await expect(remove).toBeFocused()
  await remove.click()
  await expect(cancel).toBeFocused()
  await page.goBack()
  await expect(remove).toBeFocused()
  await expect(page).toHaveURL(`${served.url}/tickets?${query}`)
  expect(writes).toStrictEqual([])
  await remove.click()
  await confirm.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect.poll(() => writes).toStrictEqual([`${served.url}/api/views?name=QA%20%2F%20Triage`])
  await expect(page.getByLabel('Saved view update')).toContainText('Deleted view QA / Triage')
  await expect(filter.getByRole('link', { name: 'QA / Triage', exact: true })).toHaveCount(0)
  await expect.poll(identities).toStrictEqual(original)
  await page.reload()
  await boardLoaded(page)
  const listed = page.waitForResponse(
    (response) => response.url() === served.url + '/api/views' && response.ok(),
  )
  await page.keyboard.press('Control+k')
  await listed
  const search = page.getByRole('combobox', { name: 'Search commands' })
  await search.fill('zzzzzzzzzzzzz')
  await expect(page.getByRole('status').filter({ hasText: 'Nothing matches.' })).toBeVisible()
  await search.fill('QA / Triage')
  await expect(page.getByRole('option').filter({ hasText: 'QA / Triage' })).toHaveCount(0)
})

test('e2e_the_save_view_form_stacks_its_button_under_a_wide_field', async ({
  api: served,
  page,
}) => {
  await page.goto(`${served.url}/tickets`)
  await boardLoaded(page)
  await page.getByRole('button', { name: 'Views', exact: true }).click()
  await expect(page.getByText('No saved views yet.', { exact: true })).toBeVisible()
  await captureDesign(page, 'saved-views')
  const input = await box(page.getByLabel('View name', { exact: true }))
  const button = await box(page.getByRole('button', { name: 'Save view', exact: true }))
  expect(input.width).toBeGreaterThanOrEqual(150)
  expect(button.y).toBeGreaterThanOrEqual(input.y + input.height)
})

test('long saved views wrap on a phone and a failed refresh can be retried without saving twice', async ({
  api,
  page,
}) => {
  const long = 'Review overdue invoices for storefront_checkout_payment_reconciliation'
  const views = [
    { name: long, query: 'label=triage' },
    ...Array.from({ length: 10 }, (_, i) => ({
      name: 'Iteration ' + String(i + 1),
      query: 'label=it' + String(i + 1),
    })),
  ]
  let writes = 0
  let refuse = false
  await page.route('**/api/views', async (route) => {
    if (route.request().method() === 'POST') {
      writes++
      views.push({ name: 'Needs approval', query: '' })
      refuse = true
      return route.fulfill({ json: {} })
    }
    if (refuse) {
      refuse = false
      return route.fulfill({ status: 503, json: { detail: 'View list temporarily unavailable' } })
    }
    return route.fulfill({ json: views })
  })
  await page.setViewportSize({ width: 360, height: 540 })
  await page.goto(api.url + '/tickets')
  await boardLoaded(page)
  await useTheme(page, 'dark')
  const trigger = page.getByRole('button', { name: 'Views', exact: true })
  await trigger.click()
  const panel = page.getByRole('dialog', { name: 'Views', exact: true })
  await expect(panel).toHaveAccessibleDescription(
    'Save the current filters for everyone in this workspace.',
  )
  const link = panel.getByRole('link', { name: long, exact: true })
  await expect(link).toBeVisible()
  await expect(link).toHaveAttribute('title', long)
  expect(
    await link.evaluate((el) => el.scrollWidth <= el.clientWidth && el.clientHeight > 40),
  ).toBe(true)
  const save = panel.getByRole('button', { name: 'Save view', exact: true })
  await expect(save).toBeInViewport({ ratio: 1 })
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect((await box(panel)).x).toBeGreaterThanOrEqual(8)
  await captureDesign(page, 'saved-views-phone')
  const input = panel.getByLabel('View name', { exact: true })
  await input.fill('Needs approval')
  await input.press('Enter')
  await expect(panel).toContainText('View list temporarily unavailable')
  await expect(input).toHaveValue('')
  await panel.getByRole('button', { name: 'Read again' }).click()
  await expect(panel).not.toContainText('View list temporarily unavailable')
  await expect(panel.getByRole('link', { name: 'Needs approval' })).toHaveCount(1)
  await expect(save).toBeInViewport({ ratio: 1 })
  expect(writes).toBe(1)
  await page.keyboard.press('Escape')
  await expect(trigger).toBeFocused()
})
