// CF-253 acceptance flows: managing a ticket's relationships from its Links section, over the
// writes sample state (CF-3 "Worked on main" is CF-1's child there).

import type { Locator, Page } from '@playwright/test'
import { Served, TIMEOUT, captureDesign, expect, toasts } from './fixtures'
import { test } from './tracked_board_fixture'

async function links(page: Page, served: Served, id: string): Promise<Locator> {
  await page.goto(`${served.url}/tickets/sample/${id}`)
  const section = page.getByRole('region', { name: 'Links', exact: true })
  await section.waitFor({ timeout: TIMEOUT })
  return section
}

test('a tracked repository accepts either ticket number and saves the stable link', async ({
  tracked,
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 680 })
  const section = await links(page, tracked, 'CF-1')
  await expect(page.getByRole('form', { name: 'Edit ticket SAM-1' })).toBeVisible()
  const children = section.getByRole('list', { name: 'Children' })
  const child = children.getByRole('link', { name: /SAM-3/ })
  await expect(child).toHaveAttribute('href', '/tickets/sample/CF-3')
  const fits = (el: Element) => el.scrollWidth <= el.clientWidth + 1
  expect(await child.getByText('Worked on main').evaluate(fits)).toBe(true)
  const opener = section.getByRole('button', { name: 'Link a ticket' })
  await opener.click()
  const find = section.getByRole('combobox', { name: 'Find a ticket by id or title' })
  for (const query of ['cf-3', 'sam-3']) {
    await find.fill(query)
    await expect(page.getByRole('option', { name: /SAM-3/ })).toBeVisible()
  }
  const choice = page.getByRole('option', { name: /SAM-3/ })
  expect(await choice.getByText('Worked on main').evaluate(fits)).toBe(true)
  await captureDesign(page, 'repository-picker-320')
  await find.press('ArrowDown')
  await find.press('Enter')
  await expect(opener).toBeFocused()
  await expect(toasts(page)).toContainText('SAM-1 is blocked by SAM-3')
  await expect.poll(() => tracked.fields('CF-1')).toMatchObject({ blocked_by: 'CF-3' })
  const blocked = section.getByRole('list', { name: 'Blocked by' })
  await expect(blocked.getByRole('link', { name: /SAM-3/ })).toHaveAttribute(
    'href',
    '/tickets/sample/CF-3',
  )
  await blocked.scrollIntoViewIfNeeded()
  await captureDesign(page, 'repository-references-320')
  await blocked.getByRole('button', { name: 'Remove SAM-3 from Blocked by' }).click()
  await expect(toasts(page)).toContainText('SAM-1 is no longer blocked by SAM-3')
  await expect(blocked).toHaveCount(0)
  await expect(child).toBeVisible()
})

test('e2e_the_links_section_lists_and_removes_children', async ({ served, writesBoard }) => {
  const section = await links(writesBoard, served, 'CF-1')
  const children = section.getByRole('list', { name: 'Children' })
  await children.getByText('Worked on main').waitFor({ timeout: TIMEOUT })
  const text = await children.innerText()

  const remove = children.getByRole('button', { name: 'Remove CF-3 from Children' })
  await expect(remove).toHaveCSS('opacity', '1')
  await remove.click()
  await expect.poll(async () => (await served.fields('CF-3')).parent ?? '').toBe('')
  await expect(children.getByRole('link', { name: /CF-3/ })).toHaveCount(0)
  await expect(children.getByRole('link', { name: /CF-2/ })).toBeVisible()

  expect(text).toContain('CF-3')
  expect(text).toContain('Worked on main')
  expect(text).toContain('Spec')
})

test('e2e_a_link_is_added_from_the_links_section', async ({ served, writesBoard }) => {
  const section = await links(writesBoard, served, 'CF-1')
  await section.getByRole('button', { name: 'Link a ticket' }).click()
  await section
    .getByRole('group', { name: 'Link kind' })
    .getByRole('button', { name: 'Blocked by' })
    .click()
  const find = section.getByRole('combobox', { name: 'Find a ticket by id or title' })
  await find.fill('Worked on main')
  await writesBoard.getByRole('option', { name: /CF-3/ }).click()
  await expect.poll(() => served.fields('CF-1')).toMatchObject({ blocked_by: 'CF-3' })
  await section
    .getByRole('list', { name: 'Blocked by' })
    .getByText('CF-3')
    .waitFor({ timeout: TIMEOUT })

  await section.getByRole('button', { name: 'Link a ticket' }).click()
  await section
    .getByRole('group', { name: 'Link kind' })
    .getByRole('button', { name: 'Parent' })
    .click()
  // The picker is open and lists the other tickets until the search narrows it.
  await expect(writesBoard.getByRole('option', { name: /CF-2\b/ })).toBeVisible()
  await find.fill('Specs written')
  await expect(writesBoard.getByText('No ticket matches.')).toBeVisible()

  await expect(writesBoard.getByRole('option', { name: /CF-1\b/ })).toHaveCount(0)
})

test('e2e_the_link_picker_takes_focus_and_gives_it_back', async ({ served, writesBoard }) => {
  const section = await links(writesBoard, served, 'CF-1')
  const opener = section.getByRole('button', { name: 'Link a ticket' })
  const find = section.getByRole('combobox', { name: 'Find a ticket by id or title' })

  await opener.click()
  await expect(find).toBeFocused()
  await find.press('Escape')
  await expect(find).toHaveCount(0)
  await expect(opener).toBeFocused()

  await opener.click()
  await find.fill('Worked on main')
  await writesBoard.getByRole('option', { name: /CF-3/ }).waitFor({ timeout: TIMEOUT })
  await find.press('ArrowDown')
  await find.press('Enter')
  await expect(find).toHaveCount(0, { timeout: TIMEOUT })
  await expect(opener).toBeFocused()
  await expect.poll(() => served.fields('CF-1')).toMatchObject({ blocked_by: 'CF-3' })
})
