// Every page over the `demo` sample: each shows what the sample filed, with no console error.
// The demo writes git repositories and transcripts under its state folder, so it gets one of its
// own rather than the default the owner's board uses.

import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { Locator, Page } from '@playwright/test'
import {
  DESIGN_VIEWPORTS,
  TIMEOUT,
  captureDesign,
  contrast,
  dropSample,
  expect,
  prepareSample,
  start,
  test,
  useTheme,
} from './fixtures'

let url = ''
let stop: (() => Promise<void>) | undefined
let schema = ''
let state = ''

// Preparing the demo writes three git repositories and runs checks and hooks: it takes a while.
const LOAD_MS = 180_000

test.describe.configure({ mode: 'serial' })

test.beforeAll(async () => {
  test.setTimeout(LOAD_MS)
  state = mkdtempSync(join(tmpdir(), 'cf-demo-'))
  const claude = join(state, 'claude')
  const agents = join(claude, 'agents')
  mkdirSync(agents, { recursive: true })
  writeFileSync(
    join(agents, 'code-reviewer.md'),
    '---\nname: code-reviewer\ndescription: Reviews a diff.\ntools: Read, Grep\n---\n',
  )
  const env = { CODE_FACTORY_STATE_DIR: state, CLAUDE_CONFIG_DIR: claude }
  schema = prepareSample('demo', env)
  const started = await start(schema, { env })
  url = started.url
  stop = started.stop
})

test.afterAll(async () => {
  await stop?.()
  dropSample(schema)
  rmSync(state, { recursive: true, force: true })
})

/** Open `path`, collecting the page's console errors and uncaught exceptions. */
async function visit(page: Page, path: string): Promise<string[]> {
  const errors: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto(`${url}${path}`)
  return errors
}

async function shows(page: Page, texts: string[]): Promise<void> {
  for (const text of texts) {
    await expect(page.getByRole('main')).toContainText(text, { timeout: TIMEOUT })
  }
}

function workingSearchSession(page: Page): Locator {
  const group = page.getByRole('list', { name: 'Sessions in shop-api', exact: true })
  return group.getByRole('listitem').filter({ hasText: 'Search ranks in-stock products first' })
}

test('e2e_a_session_row_does_not_repeat_its_repository', async ({ page }) => {
  await page.goto(url)
  const row = workingSearchSession(page)
  await expect(row).toBeVisible()
  await expect(row).not.toContainText('shop-api')
})

test('e2e_a_working_session_chip_meets_the_contrast_minimum', async ({ page }) => {
  await page.goto(url)
  const chip = workingSearchSession(page).getByText('Working', { exact: true })
  await expect(chip).toHaveAttribute('data-variant', 'info')
  for (const theme of ['light', 'dark']) {
    await useTheme(page, theme)
    expect(await contrast(chip), theme).toBeGreaterThanOrEqual(4.5)
  }
})

test('e2e_demo_tickets_show_every_column_of_the_three_repositories', async ({ page }) => {
  const errors = await visit(page, '/tickets')
  await shows(page, [
    'Gift cards',
    'Pay part of an order with a gift card',
    'Issue a gift card code on purchase',
    'Coupons expire at the end of their day',
    'Agents are stopped',
  ])
  const blocker = page.getByRole('note').filter({ hasText: 'Blocked by SA-12' })
  await expect(blocker).toBeVisible()
  expect(await blocker.evaluate((node) => node.getBoundingClientRect().height)).toBeLessThanOrEqual(
    18,
  )
  const laneCount = await page
    .getByRole('button', { name: 'Build', exact: true })
    .evaluate((lane) => {
      const pill = lane.parentElement?.querySelector('[data-lane-count-pill]')
      if (!pill) return null
      const { fontSize, height } = getComputedStyle(pill)
      return { fontSize, height }
    })
  expect(laneCount).toStrictEqual({ fontSize: '12px', height: '18px' })
  await page.getByRole('button', { name: 'Views', exact: true }).click()
  await expect(page.getByText('High priority', { exact: true })).toBeVisible()
  await expect(page.getByText('Storefront', { exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await blocker.getByRole('link', { name: 'SA-12', exact: true }).click()
  await expect(page).toHaveURL(/\/tickets\/shop-api\/CF-12$/)
  expect(errors).toStrictEqual([])
})

test('a web card points to its parent and blocker in the API repository', async ({ page }) => {
  const errors = await visit(page, '/tickets')
  const web = page.getByRole('listitem').filter({ hasText: 'Gift card field on the checkout page' })
  const link = web.getByRole('note').getByRole('link')
  await expect(link).toHaveAttribute('href', '/tickets/shop-api/CF-13')
  await expect(link).toHaveText('SA-13')
  await expect(web.getByText('↑ SA-11', { exact: true })).toBeVisible()
  await link.click()
  await expect(page).toHaveURL(/\/tickets\/shop-api\/CF-13$/)
  await expect(page.getByRole('form', { name: 'Edit ticket SA-13' })).toBeVisible()
  expect(errors).toStrictEqual([])
})

test('e2e_demo_a_ticket_shows_its_documents_and_its_question', async ({ page }) => {
  const errors = await visit(page, '/tickets')
  // A fresh schema numbers the demo's tickets from CF-1: Gift cards is the eleventh.
  await page.goto(`${url}/tickets/shop-api/CF-11`)
  await shows(page, ['Customers buy a gift card and pay with it', 'Do gift cards expire?'])
  expect(errors).toStrictEqual([])
})

test('e2e_demo_inbox_shows_the_questions_the_proposal_and_the_capture', async ({ page }) => {
  const errors = await visit(page, '/inbox')
  await shows(page, [
    'Do gift cards expire?',
    'Which is spent first when an order has a gift card and a coupon?',
    "Read the shop's timezone from settings, never from the server",
    'Ready to merge',
    'Failing checks',
    'Idle pull requests',
    // The repair run's request, held by the serving process, and the rule five answers earned.
    'sh ops/rotate_keys.sh --dry-run',
    'Rules to adopt',
    'Bash(pnpm install *)',
  ])
  await page.getByRole('button', { name: 'Past 24 hours' }).click()
  await expect(page.getByRole('region', { name: 'Delivery recap' })).toContainText('runs priced')
  const summary = page.getByRole('navigation', { name: 'Inbox summary' })
  await summary.getByRole('button', { name: /^Questions/ }).click()
  await expect(page.getByRole('heading', { name: /^Questions/ })).toBeFocused()
  const count = await page.getByRole('heading', { name: /^Questions/ }).evaluate((heading) => {
    const pill = heading.querySelector('[data-section-count]')
    if (!pill) return null
    const box = pill.getBoundingClientRect()
    const title = heading.getBoundingClientRect()
    return {
      fontSize: getComputedStyle(pill).fontSize,
      offset: Math.abs(box.y + box.height / 2 - (title.y + title.height / 2)),
    }
  })
  const mergeable = page.getByRole('region', { name: /^Ready to merge/ })
  await expect(mergeable.getByRole('listitem')).toHaveAttribute('data-slot', 'card')
  expect(count?.fontSize).toBe('12px')
  expect(count?.offset).toBeLessThan(1)
  await page.setViewportSize({ width: 390, height: 844 })
  const scrollWidth = await page.getByRole('main').evaluate((main) => {
    const scroller = main.querySelector('[data-scroller]')
    return scroller ? scroller.scrollWidth - scroller.clientWidth : -1
  })
  expect(scrollWidth).toBe(0)
  expect(errors).toStrictEqual([])
})

test('phone Inbox cards keep the full request, waiting time and decisions inside the card', async ({
  page,
}) => {
  const errors = await visit(page, '/inbox')
  const questions = page.getByRole('region', { name: /^Questions/ })
  const permissions = page.getByRole('region', { name: /^Permission requests/ })
  await expect(questions).toContainText('Do gift cards expire?')
  await expect(permissions).toContainText('sh ops/rotate_keys.sh --dry-run')
  await page.evaluate(() => document.fonts.ready)
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 720 })
    for (const section of [questions, permissions]) {
      const rows = section.getByRole('listitem')
      await expect(rows).not.toHaveCount(0)
      const clipped = await rows.evaluateAll((cards) =>
        cards.filter((card) => card.scrollWidth > card.clientWidth + 1).map((card) => card.id),
      )
      expect(clipped).toStrictEqual([])
    }
    await expect(permissions.getByRole('button', { name: 'Deny' })).toBeVisible()
    await expect(permissions.getByRole('button', { name: 'Allow' })).toBeVisible()
  }
  expect(errors).toStrictEqual([])
})

test('Inbox decisions fit with the sidebar open and when the viewport narrows', async ({
  page,
}) => {
  const errors = await visit(page, '/inbox')
  const ready = page.getByRole('region', { name: /^Ready to merge/ })
  const row = ready.getByRole('listitem')
  const open = row.getByRole('link', { name: /Open pull request/ })
  const merge = row.getByRole('button', { name: 'Merge', exact: true })
  await expect(open).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  for (const width of [1024, 900, 768, 640, 390, 320]) {
    await page.setViewportSize({ width, height: 720 })
    await row.scrollIntoViewIfNeeded()
    await expect(merge).toBeInViewport({ ratio: 1 })
    await expect(open).toBeInViewport({ ratio: 1 })
    expect(await row.evaluate((card) => card.scrollWidth - card.clientWidth), String(width)).toBe(0)
    await captureDesign(page, 'inbox-merge-' + String(width))
  }
  expect(errors).toStrictEqual([])
})

async function minimumWidth(cell: Locator, pixels: number) {
  await expect(cell).toBeVisible()
  expect((await cell.boundingBox())?.width).toBeGreaterThanOrEqual(pixels)
}

test('work tables preserve readable column widths beside the sidebar', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 660 })
  const errors = await visit(page, '/tickets/list')
  const title = page.getByRole('cell', { name: 'Gift cards', exact: true })
  await minimumWidth(title, 192)
  await captureDesign(page, 'list-compact')
  await page.setViewportSize({ width: 768, height: 820 })
  await minimumWidth(title, 192)
  await page.goto(`${url}/archive`)
  await minimumWidth(page.getByRole('cell', { name: 'Product page shows delivery estimate' }), 128)
  await page.goto(`${url}/team`)
  const row = page
    .getByRole('table', { name: 'Waiting on you', exact: true })
    .getByRole('row')
    .filter({ hasText: 'Gift cards' })
  for (const width of [768, 1024]) {
    await page.setViewportSize({ width, height: 720 })
    const times = page.getByRole('list', { name: 'Stage times' })
    await expect(times.getByRole('listitem')).toHaveCount(4)
    const columns = await times.evaluate(
      (element) => getComputedStyle(element).gridTemplateColumns.split(' ').length,
    )
    expect(columns).toBe(width === 768 ? 2 : 4)
    await minimumWidth(row.getByRole('cell', { name: 'Gift cards', exact: true }), 160)
    const actor = row.getByText('you', { exact: true })
    await expect(actor).toBeVisible()
    expect((await actor.boundingBox())?.height).toBeLessThanOrEqual(24)
    await captureDesign(page, 'team-' + String(width))
  }
  expect(errors).toStrictEqual([])
})

test('the mobile ticket list and archive keep their sort controls', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 680 })
  for (const [path, name] of [
    ['/tickets/list', 'Tickets'],
    ['/archive', 'Archived tickets'],
  ] as const) {
    const errors = await visit(page, path)
    const sort = page.getByRole('button', { name: new RegExp('^Sort by .* for ' + name + '$') })
    await expect(sort).toBeVisible()
    await sort.click()
    await page.getByRole('menuitem', { name: /^Title/ }).click()
    await expect(page).toHaveURL(/[?&]sort=title/)
    await expect(sort).toHaveText('Sort by Title')
    await expect(page.getByRole('columnheader')).toHaveCount(0)
    await expect(page.getByRole('table', { name, exact: true })).toBeVisible()
    expect(errors).toStrictEqual([])
  }
})

test('e2e_demo_sessions_and_a_session_show_the_recorded_work', async ({ page }) => {
  const errors = await visit(page, '/')
  await shows(page, [
    'Search ranks in-stock products first',
    'Pay part of an order with a gift card',
  ])
  await page.setViewportSize({ width: 320, height: 640 })
  await page.goto(`${url}/sessions/demo-search-rank`)
  await shows(page, ['Rank in-stock products above the rest'])
  const ticket = page.getByRole('link', { name: 'SA-19 Search ranks in-stock products first' })
  await expect(ticket).toHaveAttribute('href', '/tickets/shop-api/CF-19')
  const title = ticket.getByText('Search ranks in-stock products first')
  expect(await title.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  await captureDesign(page, 'session-title-320')
  expect(errors).toStrictEqual([])
})

test('e2e_demo_analytics_flow_shows_the_merges_and_scorers_the_answers', async ({ page }) => {
  const errors = await visit(page, '/analytics?range=30d')
  await shows(page, ['Shipped', 'Product images load lazily below the fold'])
  await shows(page, ['2 of 3 settled retries recovered'])
  await shows(page, ['across 3 answered questions'])
  await shows(page, ['Over budget'])
  await page.goto(`${url}/analytics/scorers`)
  await shows(page, ['test-first'])
  // The demo carries recorded runs, PRs, benchmarks and one PR linked to a scorer failure.
  await page.goto(`${url}/analytics/factory`)
  await shows(page, [
    'Agent-only commits',
    'Merged without a fix request',
    'Owner time per merge',
    'Pull request outcomes',
    'Most expensive pull requests',
    'Merge outcomes by repair round',
    'closed unmerged',
    'Review role notes',
    '21 finished, 4 failed, 0 stopped',
  ])
  const expensive = page.getByRole('table', { name: 'Most expensive pull requests' })
  await expect(expensive).toBeVisible()
  await expect(expensive.getByRole('link', { name: 'INF-18', exact: true })).toHaveAttribute(
    'href',
    '/tickets/infra/CF-18',
  )
  await page.getByRole('button', { name: 'Weekly outcomes' }).click()
  await expect(page.getByRole('table', { name: 'Weekly merge outcomes' })).toBeVisible()
  await page.getByLabel('Record a merge outcome').click()
  await expect(page.getByRole('option', { name: 'Choose a merged PR' })).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect.poll(() => page.evaluate(() => document.activeElement?.textContent)).toMatch(/ · /)
  await page.keyboard.press('Enter')
  await page.getByLabel('Owner interventions').fill('0')
  await page.getByLabel('Defects found after merge').fill('1')
  await page.getByRole('button', { name: 'Save outcome' }).click()
  await expect(page.getByText('Outcome saved')).toBeVisible()
  await page.goto(`${url}/analytics/benchmarks`)
  await shows(page, [
    'shop-api / checkout-regressions',
    'Pass@1 75% · Pass@3 100%',
    'Pass@1 50% · Pass@3 75%',
    'shop-api / review-escapes',
    'Caught 75% · False findings 0.5 · Failed 0',
  ])
  await page.goto(`${url}/analytics/self-improvement`)
  await shows(page, ['Fail the build when a change has no failing test first'])
  expect(errors).toStrictEqual([])
})

test('e2e_demo_archive_memory_agents_and_team_show_what_the_demo_filed', async ({ page }) => {
  const errors = await visit(page, '/archive')
  await shows(page, ['Checkout refunds partial orders', 'Released 1.3.0'])
  await page.goto(`${url}/archive?show=hand`)
  await shows(page, ['Product page shows delivery estimate', 'Archived by hand'])
  await page.goto(`${url}/memory`)
  await shows(page, ['Money is stored in integer cents, never floats'])
  const core = page.getByRole('region', { name: /^Core/ })
  const entries = core.getByRole('listitem')
  // Five for shop-api, two for web and one for infra.
  await expect(entries).toHaveCount(8)
  const dividers = await core.evaluate(
    (node) => node.querySelectorAll('[data-slot="item-separator"]').length,
  )
  expect(dividers).toBe(0)
  const statement = 'Money is stored in integer cents, never floats'
  const entry = core.getByRole('listitem', { name: statement })
  await expect(entry).toHaveCSS('border-radius', '8.4px')
  const proposal = page.getByRole('region', { name: /^Proposed by agents/ })
  await expect(
    proposal.getByRole('article', {
      name: "Read the shop's timezone from settings, never from the server",
    }),
  ).toBeVisible()
  await entry.getByText(statement, { exact: true }).click()
  await expect(entry.getByRole('button', { name: 'Edit' })).toBeVisible()
  await page.goto(`${url}/agents`)
  await shows(page, ['builder', 'reviewer', 'repairer', 'gpt-6.2-sol'])
  const staging = page.getByRole('link', { name: 'INF-18', exact: true })
  await expect.poll(() => staging.count()).toBeGreaterThan(0)
  for (const link of await staging.all()) {
    await expect(link).toHaveAttribute('href', '/tickets/infra/CF-18')
  }
  await expect(page.getByRole('link', { name: 'CF-18', exact: true })).toHaveCount(0)
  await expect(page.getByRole('table', { name: 'Spec run order' })).toBeVisible()
  const claude = page.getByRole('region', { name: /^Claude Code agents/ })
  const reviewer = claude.getByRole('listitem').filter({ hasText: 'code-reviewer' })
  await expect(reviewer).toHaveAttribute('data-slot', 'card')
  await page.setViewportSize({ width: 1440, height: 960 })
  await page.goto(`${url}/team`)
  await shows(page, ['Move staging to the new cluster'])
  const waitingOnYou = page.getByRole('table', { name: 'Waiting on you', exact: true })
  await expect(waitingOnYou.getByRole('columnheader', { name: 'Title' })).toBeVisible()
  await expect(waitingOnYou.getByRole('button', { name: 'Export orders as CSV' })).toBeVisible()
  const waiting = page.getByRole('table', { name: 'Waiting', exact: true })
  await expect(waiting).toBeVisible()
  const x = (table: Locator) =>
    table
      .getByRole('columnheader')
      .evaluateAll((cells) => cells.map((cell) => Math.round(cell.getBoundingClientRect().left)))
  expect(await x(waitingOnYou)).toStrictEqual(await x(waiting))
  expect(errors).toStrictEqual([])
})

async function fitsTable(page: Page, caption: string) {
  const table = page.getByRole('table', { name: caption, exact: true })
  await expect(table).toBeVisible()
  const widths = await table.evaluate((el) => {
    const container = el.parentElement
    const main = el.closest('main')
    const margin = main?.querySelector('.page-wide')
    if (!container || !margin) throw new Error('Missing table frame or page')
    const style = getComputedStyle(margin)
    const available =
      margin.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
    return {
      extra: container.scrollWidth - container.clientWidth,
      over: el.getBoundingClientRect().width - available,
    }
  })
  expect(widths.extra, caption).toBeLessThanOrEqual(1)
  expect(widths.over, caption).toBeLessThanOrEqual(1)
}

test('report tables fit the phone and keep sort, grouping and evidence controls', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 720 })
  const errors = await visit(page, '/analytics?range=30d')
  await shows(page, ['Over budget'])
  await fitsTable(page, 'Recovery results')
  await fitsTable(page, 'Gate timings')
  const sort = page.getByRole('button', { name: /Sort by .* for Gate timings/ })
  await sort.click()
  await page.getByRole('menuitem', { name: 'Slowest' }).click()
  await expect(page).toHaveURL(/gate_sort=slowest/)
  await page.goto(`${url}/analytics/factory`)
  await fitsTable(page, 'Cost per pull request by size')
  await fitsTable(page, 'Cost per pull request by component')
  const groups = page.getByRole('tablist', { name: 'Group runs by' })
  for (const group of ['Stage', 'State', 'Source', 'Model', 'Agent']) {
    await groups.getByRole('tab', { name: group, exact: true }).click()
    await fitsTable(page, 'Runs')
  }
  await page.goto(`${url}/agents`)
  await fitsTable(page, 'Scorers')
  await expect(page.getByRole('table', { name: 'Scorers' })).toContainText(
    'Did the session see a test fail before it changed the code?',
  )
  await page.goto(`${url}/analytics/self-improvement`)
  const title = page.getByRole('link', { name: /Fail the build when/ })
  await minimumWidth(title, 180)
  const number = page.getByRole('link', { name: '#26', exact: true })
  const trigger = page.getByRole('button', { name: '1 linked failure' })
  await trigger.press('Enter')
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByText('rank.py was edited before any test ran')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Open session' })).toHaveAttribute(
    'href',
    '/sessions/demo-search-rank',
  )
  const top = (el: Element) => el.getBoundingClientRect().top
  expect(Math.abs((await number.evaluate(top)) - (await title.evaluate(top)))).toBeLessThan(6)
  await captureDesign(page, 'report-failures-320')
  expect(errors).toStrictEqual([])
})

test('e2e_demo_factory_tables_fit_and_sort_on_a_phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${url}/analytics/factory`)
  for (const caption of [
    'Pull request merge outcomes by repair round',
    'Review role notes linked to fixes',
    'Most expensive pull requests',
  ]) {
    const table = page.getByRole('table', { name: caption })
    await expect(table).toBeVisible()
    const layout = await table.evaluate((node) => {
      const container = node.parentElement
      const cell = node.querySelector('tbody td')
      const row = node.querySelector('tbody tr')
      const body = node.querySelector('tbody')
      return {
        overflow: container ? container.scrollWidth - container.clientWidth : -1,
        labelDisplay: cell ? getComputedStyle(cell, '::before').display : null,
        divider: row ? getComputedStyle(row).borderBottomWidth : null,
        radius: row ? getComputedStyle(row).borderTopLeftRadius : null,
        gap: body ? getComputedStyle(body).rowGap : null,
      }
    })
    expect(layout, caption).toStrictEqual({
      overflow: 0,
      labelDisplay: 'block',
      divider: '0px',
      radius: '10.8px',
      gap: '12px',
    })
  }
  await page.getByRole('button', { name: /Sort by .* for Pull request merge outcomes/ }).click()
  await page.getByRole('menuitem', { name: 'Merged', exact: true }).click()
  await expect(page).toHaveURL(/fix_rounds_sort=merged&fix_rounds_dir=desc/)
  const heading = page.getByRole('heading', { name: /Merge outcomes by repair round/ })
  await heading.evaluate((node) => {
    node.scrollIntoView({ block: 'start' })
  })
  await captureDesign(page, 'mobile-factory-outcomes')
  await page.setViewportSize({ width: 1440, height: 960 })
  const outcomes = page.getByRole('table', { name: 'Pull request merge outcomes by repair round' })
  await expect(outcomes.getByRole('columnheader', { name: 'Merged', exact: true })).toBeVisible()
  for (const row of await outcomes.getByRole('row').all()) {
    await expect(row).toHaveCSS('display', 'table-row')
    await expect(row).toHaveCSS('border-bottom-width', '0px')
  }
})

test('e2e_demo_mobile_session_title_and_filters_fit', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(url)
  const row = workingSearchSession(page)
  await expect(row).toBeVisible({ timeout: TIMEOUT })
  const separate = await row.evaluate((node) => {
    const title = node.querySelector('[data-slot="item-content"]')
    const usage = node.querySelector('[data-slot="item-actions"]')
    return (
      !!title &&
      !!usage &&
      title.getBoundingClientRect().top >= usage.getBoundingClientRect().bottom
    )
  })
  expect(separate).toBe(true)
  const filters = page.getByRole('navigation', { name: 'Filter by state' })
  expect(await filters.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
})

const SCREENS = [
  ['sessions', '/', 'Search ranks in-stock products first'],
  ['session', '/sessions/demo-search-rank', 'Rank in-stock products above the rest'],
  ['projects', '/repositories', 'Repository readiness'],
  ['benchmarks', '/analytics/benchmarks', 'Results'],
  ['improvement', '/analytics/self-improvement', 'Pull requests'],
  ['mcp', '/agents?tab=mcp', 'Atlassian MCP'],
  ['skills', '/agents?tab=skills', 'Skill marketplaces'],
  ['swarm', '/swarm', 'Machines online'],
  ['tickets', '/tickets', 'Gift cards'],
  ['ticket-list', '/tickets/list', 'Gift cards'],
  ['ticket', '/tickets/shop-api/CF-11', 'Customers buy a gift card and pay with it'],
  ['inbox', '/inbox', 'Do gift cards expire?'],
  ['flow', '/analytics?range=30d', 'Shipped'],
  ['factory', '/analytics/factory', 'Cost per PR'],
  ['scorers', '/analytics/scorers', 'test-first'],
  ['archive', '/archive', 'Released 1.3.0'],
  ['memory', '/memory', 'Money is stored in integer cents'],
  ['agents', '/agents', 'builder'],
  ['connections', '/agents?tab=connections', 'Check'],
  ['team', '/team', 'Move staging to the new cluster'],
  ['design', '/design', 'Design'],
  ['not-found', '/missing-screen', 'Nothing at this address'],
] as const

test('e2e_demo_each_screen_fits_on_desktop_and_mobile_in_both_themes', async ({ page }) => {
  test.setTimeout(LOAD_MS * 2)
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const [mode, width, height, colorScheme] of DESIGN_VIEWPORTS) {
    await page.emulateMedia({ colorScheme })
    await page.setViewportSize({ width, height })
    for (const [name, path, text] of SCREENS) {
      await page.goto(`${url}${path}`)
      await shows(page, [text])
      const viewport = await page.evaluate(() => {
        const scroller = document.querySelector('[data-scroller]')
        const workspace = scroller?.querySelector('.page-wide')
        return {
          document: document.documentElement.scrollWidth,
          window: innerWidth,
          dark: document.documentElement.classList.contains('dark'),
          scroller: scroller?.clientWidth ?? 0,
          workspace: workspace?.getBoundingClientRect().width ?? 0,
        }
      })
      expect(viewport.document, `${name} on ${mode}`).toBeLessThanOrEqual(viewport.window)
      expect(viewport.dark, `${name} on ${mode}`).toBe(colorScheme === 'dark')
      expect(viewport.workspace, `${name} on ${mode}`).toBeGreaterThan(0)
      expect(viewport.workspace, `${name} on ${mode}`).toBeGreaterThanOrEqual(viewport.scroller - 2)
      await captureDesign(page, `${mode}-${name}`)
    }
  }
  expect(errors).toStrictEqual([])
})

test('the shell skips navigation and loading indicators respect reduced motion', async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto(url + '/design')
  const states = page.getByRole('region', { name: 'Badges and states' })
  const spinner = states.getByRole('status', { name: 'Loading', exact: true })
  await expect(spinner).toHaveCSS('animation-name', 'none')
  const animations = await states.evaluate((section) =>
    Array.from(
      section.querySelectorAll('[data-slot="skeleton"]'),
      (node) => getComputedStyle(node).animationName,
    ),
  )
  expect(animations).toStrictEqual(['none', 'none'])
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('main')).toBeFocused()
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await expect(spinner).toHaveCSS('animation-name', 'spin')
})

test('ticket decisions remain reachable at 200 percent browser zoom', async ({
  playwright,
  context: owner,
}) => {
  // Chromium's tabs API applies real browser zoom, including layout viewport and media queries.
  const extension = join(state, 'zoom-extension')
  mkdirSync(extension)
  writeFileSync(
    join(extension, 'manifest.json'),
    JSON.stringify({
      manifest_version: 3,
      name: 'Ticket zoom test',
      version: '1.0',
      background: { service_worker: 'worker.js' },
      permissions: ['tabs'],
    }),
  )
  writeFileSync(join(extension, 'worker.js'), '')
  const context = await playwright.chromium.launchPersistentContext(join(state, 'zoom-profile'), {
    channel: 'chromium',
    viewport: null,
    args: [
      '--window-size=1280,900',
      `--disable-extensions-except=${extension}`,
      `--load-extension=${extension}`,
    ],
  })
  try {
    const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent('serviceworker'))
    await context.addCookies(await owner.cookies(url))
    const page = await context.newPage()
    await page.goto(url + '/tickets/shop-api/CF-11')
    await shows(page, ['Do gift cards expire?'])
    const width = await page.evaluate(() => innerWidth)
    await worker.evaluate(async (address) => {
      const { tabs } = (
        globalThis as unknown as {
          chrome: {
            tabs: {
              query: (options: { url: string }) => Promise<{ id: number }[]>
              setZoom: (id: number, factor: number) => Promise<void>
            }
          }
        }
      ).chrome
      const [ticket] = await tabs.query({ url: address })
      if (!ticket) throw Error('Missing ticket tab')
      await tabs.setZoom(ticket.id, 2)
    }, page.url())
    await expect
      .poll(() => page.evaluate(() => innerWidth))
      .toBeLessThanOrEqual(Math.ceil(width / 2))
    const questions = page.getByRole('list', { name: 'Open questions' })
    await expect(questions.getByText('Do gift cards expire?', { exact: true })).toBeVisible()
    const answer = questions.getByRole('button', { name: 'Answer', exact: true })
    await answer.click({ trial: true })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      Math.ceil(width / 2),
    )
  } finally {
    await context.close()
  }
})

async function labelAbove(form: Locator, label: string): Promise<void> {
  const top = await form.getByLabel(label, { exact: true }).evaluate((control) => {
    const label = (control as HTMLInputElement).labels?.[0]
    return label ? control.getBoundingClientRect().top - label.getBoundingClientRect().bottom : -1
  })
  expect(top, label).toBeGreaterThanOrEqual(0)
}

test('e2e_demo_forms_keep_labels_above_their_controls', async ({ page }) => {
  test.setTimeout(LOAD_MS)
  for (const [mode, width, height] of DESIGN_VIEWPORTS.slice(0, 2)) {
    await page.setViewportSize({ width, height })
    await page.goto(`${url}/agents`)
    await page.getByRole('button', { name: 'New agent', exact: true }).click()
    const agent = page.getByRole('dialog', { name: 'New agent' })
    await expect(agent).toBeVisible()
    await labelAbove(agent, 'Name')
    await labelAbove(agent, 'Harness')
    await captureDesign(page, `${mode}-agent-form`)

    await page.goto(`${url}/agents?tab=connections`)
    await page.getByRole('button', { name: 'New connection', exact: true }).click()
    const connection = page.getByRole('dialog', { name: 'New connection' })
    await labelAbove(connection, 'Kind')
    await labelAbove(connection, 'Address')
    await captureDesign(page, `${mode}-connection-form`)

    await page.goto(`${url}/tickets`)
    await shows(page, ['Gift cards'])
    await page
      .getByRole('main')
      .getByRole('button', { name: /New ticket/ })
      .click()
    const ticket = page.getByRole('dialog', { name: 'New ticket' })
    await labelAbove(ticket, 'Title')
    await labelAbove(ticket, 'Repositories')
    await expect(ticket.getByRole('button', { name: 'Create ticket' })).toBeInViewport({ ratio: 1 })
    await captureDesign(page, `${mode}-ticket-form`)

    await page.goto(`${url}/memory`)
    await page.getByRole('button', { name: 'Add an entry', exact: true }).click()
    const memory = page.getByRole('dialog', { name: 'Add an entry' })
    await labelAbove(memory, 'Statement')
    await labelAbove(memory, 'Why')
    await captureDesign(page, `${mode}-memory-form`)
  }
})
