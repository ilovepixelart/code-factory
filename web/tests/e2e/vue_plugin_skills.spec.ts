import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { captureDesign, expect, git, useTheme } from './fixtures'
import { test } from './tracked_board_fixture'

test('load reviewed instructions from a local plugin checkout', async ({ tracked, page }) => {
  const source = join(tracked.repo, '..', 'plugins')
  const path = 'tools/skills/style/SKILL.md'
  mkdirSync(join(source, 'tools/skills/style'), { recursive: true })
  git(source, 'init', '--initial-branch=main')
  writeFileSync(join(source, path), 'Check the heading order.')
  git(source, 'add', path)
  git(source, 'commit', '-m', 'Style instructions')
  await page.goto(tracked.url + '/agents')
  await page.getByRole('tab', { name: 'Skills' }).click()
  await page.getByRole('button', { name: 'Add marketplace' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add marketplace' })
  await expect(dialog.getByLabel('Source name')).toBeFocused()
  await dialog.getByRole('textbox', { name: 'Source name' }).fill('team')
  await dialog.getByLabel('Checkout path or public GitHub URL').fill(source)
  await dialog.getByRole('button', { name: 'Connect marketplace' }).click()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button', { name: 'Preview ' + path }).click()
  await expect(page.getByText('Check the heading order.')).toBeVisible()
  await page.getByRole('checkbox', { name: path }).click()
  await page.getByRole('button', { name: /Save 1 for / }).click()
  await expect(page.getByText('1 enabled')).toBeVisible()
  await expect(page.getByRole('article', { name: 'team' })).toContainText('1 repository')
  await page.reload()
  await page.getByRole('button', { name: 'Browse skills', exact: true }).click()
  await expect(page.getByRole('checkbox', { name: path })).toBeChecked()
})

test('marketplace setup is keyboard accessible on compact screens and keeps long sources readable', async ({
  api,
  page,
}) => {
  const source = '/checkouts/' + 'a'.repeat(120)
  const writes: string[] = []
  await page.route('**/api/plugin-skills**', (route) => {
    const req = route.request()
    if (req.method() !== 'GET') {
      writes.push(req.method())
      return route.abort()
    }
    return route.fulfill({
      json: req.url().endsWith('/marketplaces')
        ? [{ name: 'review', source, revision: 'a'.repeat(40), projects: {} }]
        : ['web'],
    })
  })
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(api.url + '/agents?tab=skills')
  await useTheme(page, 'dark')
  const add = page.getByRole('button', { name: 'Add marketplace' })
  await expect(add).toBeVisible()
  expect(
    await add.evaluate((el) => el === document.getElementById('header-controls')?.lastElementChild),
  ).toBe(true)
  await add.press('Enter')
  const dialog = page.getByRole('dialog', { name: 'Add marketplace' })
  await expect(dialog.getByLabel('Source name')).toBeFocused()
  await expect(dialog.getByRole('textbox', { name: 'Commit (optional)' })).toHaveValue('')
  await captureDesign(page, 'marketplace-add')
  await page.keyboard.press('Escape')
  await expect(add).toBeFocused()
  await page.setViewportSize({ width: 360, height: 600 })
  const row = page.getByRole('article', { name: 'review' })
  await expect(row).toContainText(source)
  expect(await row.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
  await add.click()
  await dialog.getByLabel('Source name').fill('team')
  await dialog
    .getByLabel('Checkout path or public GitHub URL')
    .fill('https://user@github.com/org/repo')
  const submit = dialog.getByRole('button', { name: 'Connect marketplace' })
  await expect(submit).toBeInViewport()
  await submit.click()
  await expect(dialog.getByRole('alert')).toBeInViewport()
  expect(
    await dialog.evaluate((el) => {
      const body = el.querySelector('[data-editor-body]')
      return [el.scrollWidth - el.clientWidth, body && body.scrollWidth - body.clientWidth]
    }),
  ).toStrictEqual([0, 0])
  await captureDesign(page, 'marketplace-add-mobile')
  await page.goBack()
  await expect(dialog).toHaveCount(0)
  await expect(add).toBeFocused()
  expect(writes).toStrictEqual([])
})
