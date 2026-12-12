// Archive pages are served by the API; the ticket list pages the rows held in the browser.
import type { Page } from '@playwright/test'
import { Served, TIMEOUT, expect, test, useTheme } from './fixtures'

async function ticket(served: Served, title: string): Promise<string> {
  const result = await served.api('POST', '/api/tickets', { repository: 'sample', title })
  expect(result.status, JSON.stringify(result.json)).toBe(201)
  return (result.json as { id: string }).id
}

async function archived(served: Served): Promise<string[]> {
  const restored = await served.api('PATCH', '/api/tickets/sample/CF-4', { archived: '' })
  expect(restored.status).toBe(200)
  const newest: string[] = []
  for (let n = 100; n < 125; n++) {
    const id = await ticket(served, `Archived ${String(n)}`)
    const result = await served.api('PATCH', `/api/tickets/sample/${id}`, { archived: 'true' })
    expect(result.status).toBe(200)
    newest.unshift(id)
  }
  return newest
}

const control = (page: Page, list: string) =>
  page.getByRole('navigation', { name: `Pages of ${list}` })
const range = (page: Page, list: string) => control(page, list).getByTestId('page-range')

async function rowIds(page: Page): Promise<string[]> {
  const table = page.getByRole('table')
  const index = await table
    .getByRole('link', { name: 'ID', exact: true })
    .evaluate((link) => link.closest('th')?.cellIndex ?? -1)
  return table.getByRole('row').evaluateAll(
    (rows, column) =>
      rows.flatMap((row) => {
        const cell = row.querySelectorAll('td')[column]
        return cell ? [cell.textContent.trim()] : []
      }),
    index,
  )
}

// CF-1191-R1, CF-1191-R3, CF-1191-R9
test('the_page_lives_in_the_address', async ({ served, page }) => {
  const newest = await archived(served)
  const asked: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/api/archive')) asked.push(new URL(request.url()).search)
  })
  await page.goto(`${served.url}/archive?size=10`)
  const nav = control(page, 'archived tickets')
  await expect(range(page, 'archived tickets')).toHaveText('1 to 10 of 25', { timeout: TIMEOUT })

  await nav.getByRole('link', { name: 'Page 2', exact: true }).click()

  await expect(range(page, 'archived tickets')).toHaveText('11 to 20 of 25')
  expect(await rowIds(page)).toStrictEqual(newest.slice(10, 20))
  await expect(nav.getByRole('link', { name: 'Page 2', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(nav.getByTestId('page-number')).toHaveText(['1', '2', '3'])
  expect(new URL(page.url()).search).toBe('?page=2&size=10')
  await expect(page.getByRole('heading', { name: /^Archived tickets\s*,\s*25$/ })).toBeVisible()
  expect(asked.at(-1)).toBe('?q=&sort=&dir=&page=2&size=10')

  await page.goBack()

  await expect(range(page, 'archived tickets')).toHaveText('1 to 10 of 25')
  expect(new URL(page.url()).search).toBe('?size=10')
  expect((await rowIds(page))[0]).toBe(newest[0])
})

// CF-1191-R4
test('search_filter_sort_or_size_return_to_page_one', async ({ served, page }) => {
  const newest = await archived(served)
  const second = `${served.url}/archive?page=2&size=10`
  const shown = range(page, 'archived tickets')

  await page.goto(second)
  await expect(shown).toHaveText('11 to 20 of 25', { timeout: TIMEOUT })
  await page.getByRole('searchbox', { name: 'Search archived tickets' }).fill('Archived 11')
  await expect.poll(() => rowIds(page)).toStrictEqual(newest.slice(5, 15))
  await expect(control(page, 'archived tickets')).toHaveCount(0)
  expect(new URL(page.url()).searchParams.get('page')).toBeNull()

  await page.goto(second)
  await expect(shown).toHaveText('11 to 20 of 25', { timeout: TIMEOUT })
  await page.getByRole('link', { name: 'ID', exact: true }).click()
  await expect(shown).toHaveText('1 to 10 of 25')
  expect((await rowIds(page))[0]).toBe(newest[0])
  expect(new URL(page.url()).searchParams.get('page')).toBeNull()
  expect(new URL(page.url()).searchParams.get('size')).toBe('10')

  await page.goto(second)
  await expect(shown).toHaveText('11 to 20 of 25', { timeout: TIMEOUT })
  await control(page, 'archived tickets').getByRole('button', { name: '10 per page' }).click()
  await page.getByRole('menuitem', { name: '25 per page' }).click()
  await expect.poll(async () => (await rowIds(page)).length).toBe(25)
  await expect(control(page, 'archived tickets')).toHaveCount(0)
  expect(new URL(page.url()).search).toBe('?size=25')
})

// CF-1191-R5
test('a_page_past_the_end_shows_the_last', async ({ served, page }) => {
  const newest = await archived(served)

  await page.goto(`${served.url}/archive?page=9&size=10`)

  const nav = control(page, 'archived tickets')
  await expect(range(page, 'archived tickets')).toHaveText('21 to 25 of 25', { timeout: TIMEOUT })
  expect(await rowIds(page)).toStrictEqual(newest.slice(20))
  await expect(nav.getByRole('link', { name: 'Next Page' })).toHaveCount(0)
  await expect.poll(() => new URL(page.url()).search).toBe('?page=3&size=10')

  await page.goto(`${served.url}/archive?page=abc&size=7`)

  await expect.poll(async () => (await rowIds(page)).length, { timeout: TIMEOUT }).toBe(25)
  await expect(nav).toHaveCount(0)
})

// CF-1191-R2
test('one_page_or_none_draws_no_control', async ({ served, page }) => {
  await archived(served)
  const search = page.getByRole('searchbox', { name: 'Search archived tickets' })
  const nav = control(page, 'archived tickets')

  await page.goto(`${served.url}/archive`)
  await expect.poll(async () => (await rowIds(page)).length, { timeout: TIMEOUT }).toBe(25)
  await expect(nav).toHaveCount(0)
  await search.fill('Archived 10')
  await expect.poll(async () => (await rowIds(page)).length).toBe(10)
  await expect(nav).toHaveCount(0)
  await search.fill('zebra')
  await expect(page.getByText('No archived ticket matches “zebra”')).toBeVisible()
  await expect(nav).toHaveCount(0)
})

// CF-1191-R10
test('browser_paged_lists_use_the_shared_control', async ({ served, page }) => {
  const listed: string[] = []
  for (let n = 100; n < 220; n++) listed.push(await ticket(served, `Listed ${String(n)}`))

  await page.goto(`${served.url}/tickets/list?q=Listed&sort=id&dir=asc`)
  const nav = control(page, 'tickets')
  await expect(range(page, 'tickets')).toHaveText('1 to 50 of 120', { timeout: TIMEOUT })
  await nav.getByRole('link', { name: 'Page 3', exact: true }).click()

  await expect(range(page, 'tickets')).toHaveText('101 to 120 of 120')
  expect(await rowIds(page)).toStrictEqual(listed.slice(100))
  expect(new URL(page.url()).searchParams.get('page')).toBe('3')

  await page.getByRole('searchbox', { name: 'Filter cards' }).fill('Listed 21')

  await expect.poll(() => rowIds(page)).toStrictEqual(listed.slice(110))
  await expect(nav).toHaveCount(0)
  expect(new URL(page.url()).searchParams.get('page')).toBeNull()
})

// CF-1191-R13
test('page_nav_design_rules', async ({ served, page }) => {
  await archived(served)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${served.url}/archive?page=2&size=10`)
  const nav = control(page, 'archived tickets')
  await expect(range(page, 'archived tickets')).toHaveText('11 to 20 of 25', { timeout: TIMEOUT })

  await expect(nav.getByTestId('page-of')).toHaveText('Page 2 of 3')
  await expect(nav.getByTestId('page-of')).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Previous Page' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Next Page' })).toBeVisible()
  await expect(nav.getByRole('button', { name: '10 per page' })).toHaveText('10 per page')
  await expect(nav.getByRole('button', { name: '10 per page' })).toBeVisible()
  for (const number of await nav.getByTestId('page-number').all()) {
    await expect(number).toBeHidden()
  }
  for (const theme of ['light', 'dark']) {
    await useTheme(page, theme)
    const sideways = await page.evaluate(() => {
      const main = document.querySelector('[data-scroller]')
      return [
        document.documentElement.scrollWidth - document.documentElement.clientWidth,
        main ? main.scrollWidth - main.clientWidth : 0,
      ]
    })
    expect(sideways, theme).toStrictEqual([0, 0])
  }
  const inline = await page.evaluate(() => ({
    handlers: [...document.querySelectorAll('*')].filter((e) =>
      [...e.attributes].some((a) => a.name.startsWith('on')),
    ).length,
    scripts: [...document.querySelectorAll('script:not([src])')].length,
    styles: [...document.querySelectorAll('body style')].length,
  }))
  expect(inline).toStrictEqual({ handlers: 0, scripts: 0, styles: 0 })
})

// CF-1191-R14
test('the_design_page_shows_the_page_control', async ({ served, page }) => {
  await page.goto(`${served.url}/design`)

  const nav = control(page, 'the example list')
  await expect(range(page, 'the example list')).toHaveText('11 to 20 of 247', { timeout: TIMEOUT })
  await expect(nav.getByRole('link', { name: 'Page 2', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
})
