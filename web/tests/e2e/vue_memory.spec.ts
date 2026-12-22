// CF-213 acceptance flows: the Memory, Archive and Design pages of the Vue board, served by the
// server over the writes sample state.

import type { Locator, Page } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { TIMEOUT, expect, git, present, scroller, seedMemory, test as base } from './fixtures'

const test = base.extend({
  served: async ({ served }, use, info) => {
    const root = info.outputPath('sample')
    mkdirSync(root, { recursive: true })
    git(root, 'init', '-b', 'main')
    served.command(['halt'])
    served.command(['track', root])
    await use(served)
  },
})
const day = new Date().toISOString().slice(0, 10)
const RULE = {
  day,
  kind: 'rule',
  statement: 'Keep every rule small',
  source: 'conversation',
  why: 'Keep the rule readable',
} as const
const LESSON = {
  day,
  kind: 'lesson',
  statement: 'The gate ran twice',
  source: 'CF-2',
  why: 'Avoid duplicate work',
} as const

test('e2e_the_memory_page_shows_and_searches', async ({ served, writesBoard }) => {
  const [rule] = seedMemory(served, [RULE, LESSON])
  await writesBoard.goto(`${served.url}/memory`)
  const core = writesBoard.getByRole('region', { name: /^Core\b/ })
  await core.getByText('Keep every rule small').waitFor({ timeout: TIMEOUT })
  const lesson = core.getByRole('listitem', { name: 'The gate ran twice', exact: true })
  const unguarded = lesson.getByText('no guard', { exact: true })
  await expect(unguarded).toBeHidden()
  await lesson.getByText('The gate ran twice').click()
  await expect(unguarded).toBeVisible()
  await writesBoard
    .getByRole('searchbox', { name: 'Search what the repository knows' })
    .fill('rule')
  const results = writesBoard.getByRole('region', { name: /^Search results/ })
  await results
    .getByText('sample/memory/' + present(rule, 'seeded rule'))
    .waitFor({ timeout: TIMEOUT })

  await expect(core.getByRole('listitem')).toHaveCount(5)
  expect(writesBoard.url().endsWith('/memory?q=rule')).toBe(true)
})

// CF-367: a heading's count is read apart from its title, after a comma.
test('e2e_a_section_heading_reads_its_title_and_count_apart', async ({ served, writesBoard }) => {
  seedMemory(served, [RULE, LESSON])
  await writesBoard.goto(`${served.url}/memory`)
  const core = writesBoard.getByRole('heading', { name: /^Core/, level: 2 })
  await core.waitFor({ timeout: TIMEOUT })
  const history = writesBoard.getByRole('heading', { name: /^History/, level: 2 })

  await expect(core).toHaveAccessibleName(/^Core\s*,\s*5$/)
  await expect(history).toHaveCount(0)
  await expect(writesBoard.getByRole('region', { name: /^Core\s*,\s*5$/ })).toHaveCount(1)
})

/** Search the Memory page for `words`; the results region once a row holding `path` shows. */
async function search(page: Page, url: string, words: string, path: string): Promise<Locator> {
  await page.goto(`${url}/memory`)
  await page.getByRole('searchbox', { name: 'Search what the repository knows' }).fill(words)
  const results = page.getByRole('region', { name: /^Search results/ })
  await results.getByText(path, { exact: true }).waitFor({ timeout: TIMEOUT })
  return results
}

test('e2e_a_ticket_result_opens_its_ticket', async ({ served, writesBoard }) => {
  const path = 'sample/tickets/CF-2/spec.md'
  const results = await search(writesBoard, served.url, 'Started', path)

  await results.getByRole('link', { name: path }).click()

  await writesBoard.waitForURL('**/tickets/sample/CF-2', { timeout: TIMEOUT })
  await expect(writesBoard.getByRole('heading', { name: 'SAM-2' })).toBeVisible()
})

// CF-1171-R4 (CF-1171-A2): the result opens the entry's closed row, in view.
test('e2e_a_memory_result_opens_its_entry', async ({ served, writesBoard }) => {
  const id = present(seedMemory(served, [LESSON])[0], 'seeded lesson')
  const path = `sample/memory/${id}`
  const results = await search(writesBoard, served.url, 'ran twice', path)
  const row = results
    .getByRole('listitem')
    .filter({ has: writesBoard.getByRole('link', { name: path, exact: true }) })
  const snippet = await row.textContent()

  await row.getByRole('link', { name: path }).click()

  await writesBoard.waitForURL(`**#${id}`, { timeout: TIMEOUT })
  expect(snippet).not.toContain('---')
  const entry = writesBoard
    .getByRole('region', { name: /^Core\b/ })
    .getByRole('listitem', { name: 'The gate ran twice', exact: true })
  await expect(entry).toHaveAttribute('id', id)
  await expect(entry).toBeInViewport()
  await expect(entry.getByRole('button', { name: 'Mark reviewed' })).toBeVisible()
})

// CF-1195: the search results are paged by the server and the heading counts every match.
test('e2e_search_results_page_and_count_every_match', async ({ served, writesBoard }) => {
  seedMemory(
    served,
    Array.from({ length: 12 }, (_, n) => ({ ...RULE, statement: `Zephyr rule ${String(n + 10)}` })),
  )
  await writesBoard.goto(`${served.url}/memory?q=zephyr&size=10`)
  const results = writesBoard.getByRole('region', { name: /^Search results/ })
  const nav = writesBoard.getByRole('navigation', { name: 'Pages of the search results' })

  await expect(results.getByRole('listitem')).toHaveCount(10, { timeout: TIMEOUT })
  await expect(results.getByRole('heading', { name: /^Search results/ })).toHaveAccessibleName(
    /^Search results\s*,\s*12$/,
  )
  await expect(nav.getByTestId('page-range')).toHaveText('1 to 10 of 12')
  await nav.getByRole('link', { name: 'Next Page' }).click()
  await expect(nav.getByTestId('page-range')).toHaveText('11 to 12 of 12')
  await expect(results.getByRole('listitem')).toHaveCount(2)
  expect(writesBoard.url()).toContain('page=2')
})

// Historical test ID. The UI now offers only archive or restore, never delete.
test('e2e_the_archive_restores_and_deletes', async ({ served, writesBoard }) => {
  expect((await served.api('PATCH', '/api/tickets/sample/CF-2', { archived: 'true' })).status).toBe(
    200,
  )
  await writesBoard.goto(`${served.url}/archive`)
  const table = writesBoard.getByRole('table')
  await table.getByRole('link', { name: 'Id' }).click()
  await writesBoard.waitForURL('**/archive?sort=id&dir=desc', { timeout: TIMEOUT })
  await table.getByRole('link', { name: 'Id' }).click()
  await writesBoard.waitForURL('**/archive?sort=id&dir=asc', { timeout: TIMEOUT })
  const rows = table.getByRole('row').filter({ has: writesBoard.getByRole('cell') })
  const ids = rows.getByRole('cell').filter({ hasText: /^SAM-\d+$/ })
  await expect(ids).toHaveText(['SAM-2', 'SAM-4'])
  await expect(table.getByRole('link', { name: 'SAM-2', exact: true })).toHaveAttribute(
    'href',
    '/tickets/sample/CF-2',
  )
  const search = writesBoard.getByRole('searchbox', { name: 'Search archived tickets' })
  await search.fill('sam-2')
  await expect(ids).toHaveText(['SAM-2'])
  await search.clear()
  await expect(ids).toHaveText(['SAM-2', 'SAM-4'])
  await table.getByRole('button', { name: 'Restore SAM-2' }).click()
  await expect(ids).toHaveText(['SAM-4'])
  await expect(table.getByRole('button', { name: /Delete/ })).toHaveCount(0)
  expect((await served.fields('CF-2')).archived).toBe(false)
  const remaining = await served.api('GET', '/api/tickets/sample/CF-4')
  expect(remaining.status).toBe(200)
  expect(remaining.json).toMatchObject({ ticket: { archived: true } })
})

test('e2e_the_design_page_shows_the_language', async ({ served, writesBoard }) => {
  await writesBoard.goto(`${served.url}/design`)
  for (const heading of ['Theme', 'Button', 'Fields', 'Badges and states', 'Components']) {
    await writesBoard
      .getByRole('heading', { name: heading, exact: true })
      .waitFor({ timeout: TIMEOUT })
  }

  await expect(writesBoard.getByTestId('swatch-stage-spec')).toBeVisible()
})

const LONG = {
  ...RULE,
  statement: `Keep ${'src/very/deeply/nested/module/path/'.repeat(4)}file.rs readable on a phone`,
}
const GUARDED = {
  ...LESSON,
  statement: 'Keep the guard named',
  guard: `${'a_test_function_named_at_length_'.repeat(3)}end`,
}

// CF-1171-R8 (CF-1171-A3): at a phone's width the page scrolls only vertically.
test('e2e_the_memory_page_fits_a_phone', async ({ served, writesBoard }) => {
  seedMemory(served, [RULE, LESSON, LONG, GUARDED])
  await writesBoard.setViewportSize({ width: 390, height: 844 })
  await writesBoard.goto(`${served.url}/memory`)
  await writesBoard
    .getByRole('region', { name: /^Core\b/ })
    .getByRole('listitem', { name: 'Keep every rule small' })
    .waitFor({ timeout: TIMEOUT })
  const wide = (e: Element) => e.scrollWidth - e.clientWidth

  const root = await writesBoard.evaluate(() => {
    const html = document.documentElement
    return html.scrollWidth - html.clientWidth
  })
  expect([await scroller(writesBoard).evaluate(wide), root]).toStrictEqual([0, 0])
})

test('e2e_memory_expiry_ends_recall_and_can_be_cleared', async ({ served, writesBoard }) => {
  seedMemory(served, [LESSON])
  await writesBoard.goto(`${served.url}/memory`)
  const core = writesBoard.getByRole('region', { name: /^Core\b/ })
  const lesson = core.getByRole('listitem', { name: LESSON.statement, exact: true })
  await lesson.getByText(LESSON.statement, { exact: true }).click()
  await lesson.getByRole('button', { name: 'Edit', exact: true }).click()
  const editor = writesBoard.getByRole('dialog', { name: 'Edit the entry' })
  await editor.getByLabel('Last active day (UTC)').fill('2020-01-01')
  await editor.getByRole('button', { name: 'Save and mark reviewed' }).click()
  await expect(editor).toBeHidden()
  const history = writesBoard.getByRole('region', { name: /^History/ })
  await history.getByRole('button', { name: 'Show' }).click()
  await expect(history.getByText('expired 2020-01-01')).toBeVisible()
  await expect(lesson).toHaveCount(0)
  await history.getByRole('button', { name: 'Clear expiry and restore' }).click()
  await expect(lesson).toBeVisible()
  await expect(history).toHaveCount(0)
})
