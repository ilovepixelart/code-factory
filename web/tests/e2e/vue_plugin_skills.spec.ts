import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, git } from './fixtures'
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
  await page.getByLabel('Source name').fill('team')
  await page.getByLabel('Checkout path or public GitHub URL').fill(source)
  await page.getByRole('button', { name: 'Connect marketplace' }).click()
  await page.getByRole('button', { name: 'Preview ' + path }).click()
  await expect(page.getByText('Check the heading order.')).toBeVisible()
  await page.getByRole('checkbox', { name: path }).click()
  await page.getByRole('button', { name: /Save 1 for / }).click()
  await expect(page.getByText('1 enabled')).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Browse skills', exact: true }).click()
  await expect(page.getByRole('checkbox', { name: path })).toBeChecked()
})
