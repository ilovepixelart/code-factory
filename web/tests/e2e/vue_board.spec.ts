// CF-207 acceptance flows: the Vue board, served by the server, over the api sample state.

import type { Page } from '@playwright/test'
import { type Board, STAGE_LABELS, STAGES } from '../../src/lib/board'
import {
  type Served,
  TIMEOUT,
  drawnIn,
  box,
  card,
  cards,
  expect,
  serve,
  sidebar,
  test,
  boardLoaded,
} from './fixtures'

function column(page: Page, label: string) {
  return page.getByRole('region', { name: label, exact: true })
}

// Add transient rendering cases to the real sample without launching agents or opening PRs.
async function withCardFacts(page: Page, served: Served) {
  const result = await served.api('GET', '/api/board')
  expect(result.status).toBe(200)
  const board = result.json as Board
  board.limits.spec = 1
  board.problems.push({
    repository: 'sample',
    file: 'bad.md',
    path: '/sample/bad.md',
    reason: 'Invalid ticket',
  })
  for (const item of board.columns.spec) {
    if (item.id === 'CF-1') {
      item.checklist = [1, 3]
      item.open_questions = 3
      item.halted = 'agent failed (exit 1)'
    }
    if (item.id === 'CF-3') {
      item.declared = 'spec'
      item.days_in_column = 9
    }
    if (item.id === 'CF-7') item.check = { passed: false, commit: 'abc' }
  }
  for (const item of board.columns.build) {
    if (item.id !== 'CF-2') continue
    item.check = { passed: true, commit: 'def' }
    item.spent = 4.25
    item.pull = {
      state: 'open',
      review: 'approved',
      ci: 'passed',
      head: 'def',
      url: 'https://example.test/pull/2',
      at: '',
    }
    item.runs = [
      { id: 'build', stage: 'build', iteration: 2, attempt: 0, loop: true, max_iterations: 8 },
    ]
  }
  await page.route('**/api/board', (route) => route.fulfill({ json: board }))
}

test('e2e_the_vue_board_shows_every_card_value', async ({ api: served, page }) => {
  await withCardFacts(page, served)
  await page.goto(`${served.url}/tickets`)
  const frd = column(page, 'Spec')
  // CF-2 has a branch, so it is in Build.
  const bug = card(column(page, 'Build'), 'CF-2')
  await bug.waitFor({ timeout: TIMEOUT })
  const text = await bug.innerText()

  await expect(page.getByRole('heading', { name: 'Tickets', level: 1 })).toBeVisible()
  await expect(column(page, 'Spec').getByRole('heading', { level: 2 })).toContainText('4/1')
  for (const value of [
    'CF-2',
    '↑ CF-1',
    'Bug',
    'High',
    'A bug in flight',
    'Blocked: waiting on design',
    'ui',
    'agents',
    'Checks passed',
    'PR #2',
    'Approved',
    '$4.25 of $2.50',
    'Agent · Build · iteration 2 of 8',
    'sample',
    'ticket/cf-2',
    'AL',
  ]) {
    expect(text, value).toContain(value)
  }
  // CF-1021: CF-1 holds documents only, so it is queued and CF-2 is not over the limit.
  expect(text).not.toContain('over the WIP limit')
  const first = await card(frd, 'CF-1').innerText()
  const expectedFirst = ['3 open questions', 'Stopped: agent failed (exit 1)', '1/3', '0/2']
  expect(expectedFirst.filter((value) => !first.includes(value))).toStrictEqual([])
  await expect(card(column(page, 'Spec'), 'CF-3')).toContainText('Blocked by CF-2')
  await expect(page.getByRole('main')).toContainText('Ticket problems')
  await expect(card(frd, 'CF-7', 'second')).toContainText('Checks failed')
})

test('e2e_view_settings_in_the_address_narrow_the_board', async ({ api: served, page }) => {
  await page.goto(`${served.url}/tickets?type=bug`)
  await card(page, 'CF-2').waitFor({ timeout: TIMEOUT })
  await expect(cards(page)).toHaveCount(1)
  await expect(page.getByLabel('Active filters').getByText('type: bug')).toBeVisible()

  await page.goto(`${served.url}/tickets?lanes=repository`)
  await card(page, 'CF-2').waitFor({ timeout: TIMEOUT })
  await expect(column(page, 'Spec').getByRole('heading', { level: 3 })).toHaveText([
    /^sample\s*\d+$/,
    /^second\s*\d+$/,
  ])

  await page.goto(`${served.url}/tickets/list?sort=title&dir=desc`)
  const titleLinks = page
    .getByRole('row')
    .filter({ has: page.getByRole('cell') })
    .getByRole('link')
  await expect(titleLinks).not.toHaveCount(0, { timeout: TIMEOUT })
  const titles = await titleLinks.allTextContents()
  const sorted = [...titles].sort((a, b) => {
    const [x, y] = [a.toLowerCase(), b.toLowerCase()]
    return x < y ? 1 : x > y ? -1 : 0
  })
  await expect(titleLinks).toHaveText(sorted)

  await page.goto(`${served.url}/tickets?q=main`)
  await card(page, 'CF-3').waitFor({ timeout: TIMEOUT })
  await expect(cards(page)).toHaveCount(1)
})

test('e2e_columns_fold_and_the_board_pans', async ({ api: served, page }) => {
  await page.setViewportSize({ width: 900, height: 700 })
  await page.goto(`${served.url}/tickets`)
  const review = column(page, 'Review')
  await review.waitFor({ timeout: TIMEOUT })
  await expect(review).toHaveAttribute('data-collapsed')

  await review.getByRole('button', { name: 'Review', exact: true }).click()
  await expect(review).not.toHaveAttribute('data-collapsed')
  await page.reload()
  await boardLoaded(page)
  await expect(column(page, 'Review')).not.toHaveAttribute('data-collapsed')

  const spec = column(page, 'Spec')
  const { x, y, width, height } = await box(spec)
  // The gap between two columns is the board itself, away from any card.
  await page.mouse.move(x + width + 6, y + height / 2)
  await page.mouse.down()
  await page.mouse.move(x + 10, y + height / 2, { steps: 5 })
  await page.mouse.up()
  await expect.poll(async () => (await box(spec)).x).toBeLessThan(x)
})

test('e2e_the_keyboard_reaches_the_command_menu_and_shortcuts', async ({ api: served, page }) => {
  await page.goto(`${served.url}/tickets`)
  await card(page, 'CF-2').waitFor({ timeout: TIMEOUT })

  await page.keyboard.press('Meta+k')
  const menu = page.getByRole('dialog', { name: 'Command menu' })
  await menu.getByRole('combobox', { name: 'Search commands' }).fill('CF-2')
  await expect(menu.getByRole('option').filter({ hasText: 'A bug in flight' })).not.toHaveCount(0)
  await page.keyboard.press('Enter')
  await page.waitForURL(/\/tickets\/sample\/CF-2$/)

  await page.goto(`${served.url}/tickets`)
  await boardLoaded(page)
  await page.keyboard.press('?')
  const shortcuts = page.getByRole('dialog', { name: 'Keyboard shortcuts' })
  await expect(shortcuts).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(shortcuts).toBeHidden()
  await page.keyboard.press('/')
  await expect(page.getByLabel('Filter cards')).toBeFocused()
  await page.getByRole('heading', { name: 'Tickets', level: 1 }).click()
  await page.keyboard.press('[')
  await expect(sidebar(page)).toHaveAttribute('data-state', 'collapsed')
  await page.keyboard.press('g')
  await page.keyboard.press('s')
  await page.waitForURL(/\/sessions$|\/$/)
})

test('e2e_the_board_follows_changes', async ({ served, page }) => {
  await page.goto(`${served.url}/tickets`)
  const worked = card(page, 'CF-3')
  await worked.waitFor({ timeout: TIMEOUT })
  const changed = await served.api('PATCH', '/api/tickets/sample/CF-3', {
    title: 'Renamed from another client',
  })
  expect(changed.status).toBe(200)
  await expect(worked.getByText('Renamed from another client')).toBeVisible({ timeout: TIMEOUT })
})

for (const theme of ['light', 'dark'] as const) {
  test(`e2e_the_vue_board_draws_the_board_theme_colours[${theme}]`, async ({
    api: served,
    browser,
  }) => {
    const context = await browser.newContext({ colorScheme: theme })
    const page = await context.newPage()
    await withCardFacts(page, served)
    await page.goto(`${served.url}/tickets`)
    const age = card(page, 'CF-3').getByText('9 days in Spec')
    await age.waitFor({ timeout: TIMEOUT })

    expect(await drawnIn(age, 'foreground')).toBe(true)
    await context.close()
  })
}

// CF-494: at the columns' narrowest, the widest count beside it, every description shows whole.
test('e2e_every_column_description_shows_whole', async ({ api: served, page }) => {
  await page.goto(`${served.url}/tickets`)
  await boardLoaded(page)
  const label = new RegExp(`^(${Object.values(STAGE_LABELS).join('|')})$`)
  const folded = page.getByRole('main').getByRole('button', { name: label, expanded: false })
  // Last first: opening a column drops it from `folded`, which would shift the ones after it.
  for (const fold of (await folded.all()).reverse()) await fold.click()
  await expect(folded).toHaveCount(0)
  const headers = page.getByRole('region', { name: label }).getByRole('heading', { level: 2 })
  await expect(headers).toHaveCount(STAGES.length)
  // The description is the header's text that truncates; it has no role of its own.
  const cut = await headers.evaluateAll((all) =>
    all
      .map(
        (h) =>
          [...h.querySelectorAll(':scope > span')].find(
            (span) => getComputedStyle(span).textOverflow === 'ellipsis',
          ) ?? null,
      )
      .filter((hint) => hint === null || hint.scrollWidth > hint.clientWidth)
      .map((hint) => (hint ? `${hint.textContent} (${String(hint.clientWidth)}px)` : 'none')),
  )

  expect(cut).toStrictEqual([])
})

test('e2e_a_cards_menu_button_is_drawn_beside_its_priority_on_touch', async ({
  api: served,
  browser,
}) => {
  const context = await browser.newContext({
    hasTouch: true,
    isMobile: true,
    viewport: { width: 390, height: 844 },
  })
  const page = await context.newPage()
  await page.goto(`${served.url}/tickets`)
  const bug = card(page, 'CF-2')
  await bug.waitFor({ timeout: TIMEOUT })
  const trigger = bug.getByLabel('Actions for CF-2', { exact: true }).filter({ visible: true })
  const priority = bug.getByText('High', { exact: true })
  const [button, label] = [await box(trigger), await box(priority)]
  await expect(trigger).toHaveCSS('opacity', '1')
  await context.close()

  expect(label.x + label.width).toBeLessThanOrEqual(button.x)
})

// The menu button's box stays 24 px in the card's corner while its hit area reaches 44 px, and
// the extra area never takes a tap meant for the title or priority.
test('e2e_a_cards_menu_button_has_a_44px_hit_area_on_touch', async ({ api: served, browser }) => {
  const context = await browser.newContext({
    hasTouch: true,
    isMobile: true,
    viewport: { width: 390, height: 844 },
  })
  const page = await context.newPage()
  await page.goto(`${served.url}/tickets`)
  const bug = card(page, 'CF-2')
  await bug.waitFor({ timeout: TIMEOUT })
  const trigger = bug.getByLabel('Actions for CF-2', { exact: true }).filter({ visible: true })
  await bug.evaluate((element) => {
    element.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' })
  })
  const drawn = await box(trigger)
  const centre = { x: drawn.x + drawn.width / 2, y: drawn.y + drawn.height / 2 }
  // The card clips at 6 px beyond the glyph, so up and right reach the card's edge (about 17 px), not 20 px.
  const hits = await trigger.evaluate((button, c) => {
    const owner = (dx: number, dy: number) =>
      document.elementFromPoint(c.x + dx, c.y + dy)?.closest('button') === button
    return { left: owner(-20, 0), right: owner(15, 0), up: owner(0, -15), down: owner(0, 20) }
  }, centre)
  const [title, priority] = [
    await box(bug.getByRole('link', { name: 'A bug in flight' })),
    await box(bug.getByText('High', { exact: true })),
  ]
  const taken = await page.evaluate(
    (points) =>
      points.map(([x, y]) => document.elementFromPoint(x, y)?.closest('[data-js-menu]') !== null),
    [
      [title.x + 4, title.y + title.height / 2],
      [priority.x + priority.width / 2, priority.y + priority.height / 2],
    ] as [number, number][],
  )
  await context.close()

  expect(drawn.width).toBe(24)
  expect(hits).toStrictEqual({ left: true, right: true, up: true, down: true })
  expect(taken).toStrictEqual([false, false])
})

test('e2e_a_filter_with_no_match_says_so_on_the_board_and_the_list', async ({
  api: served,
  page,
}) => {
  await page.goto(`${served.url}/tickets`)
  await boardLoaded(page)
  await page.getByRole('searchbox', { name: 'Filter cards' }).fill('zzzqqq')
  await expect(page.getByText('No tickets match the filter.')).toBeVisible()

  await page.goto(`${served.url}/tickets/list`)
  await page.getByRole('searchbox', { name: 'Filter cards' }).fill('zzzqqq')
  await expect(page.getByText('No tickets match the filter.')).toBeVisible()
  await expect(page.getByText('Clear a filter or try a different search.')).toBeVisible()
})

test('e2e_a_board_with_no_ticket_says_so', async ({ page }) => {
  const { served, stop } = await serve('empty')
  try {
    await page.goto(`${served.url}/tickets`)
    await expect(page.getByText('File your first ticket')).toBeVisible({ timeout: TIMEOUT })
  } finally {
    await stop()
  }
})

test('e2e_repository_lanes_share_row_heights_across_stages', async ({ api: served, page }) => {
  await page.goto(`${served.url}/tickets?lanes=repository`)
  await card(page, 'CF-2').waitFor({ timeout: TIMEOUT })
  const second = (stage: string) =>
    column(page, stage).getByRole('heading', { level: 3, name: /^second/ })
  await expect(second('Build')).toBeVisible()
  await page.evaluate(() => document.fonts.ready.then(() => true))
  for (const width of [1024, 390]) {
    await page.setViewportSize({ width, height: 660 })
    const [spec, build] = await Promise.all([box(second('Spec')), box(second('Build'))])
    expect(Math.abs(spec.y - build.y)).toBeLessThan(1)
  }
})

test('grouped_board_opens_a_folded_column_from_below_the_header', async ({ api: served, page }) => {
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(`${served.url}/tickets?lanes=repository`)
  await boardLoaded(page)
  const review = column(page, 'Review')
  await expect(review).toHaveAttribute('data-collapsed')
  await review.getByRole('button', { name: 'Review', exact: true }).scrollIntoViewIfNeeded()
  const { x, y, width } = await box(review)
  await page.mouse.click(x + width / 2, y + 234)
  await expect(review).not.toHaveAttribute('data-collapsed')
})

test('grouped_board_keeps_long_repository_names_inside_the_column', async ({
  api: served,
  page,
}) => {
  const board = (await served.api('GET', '/api/board')).json as Board
  const repository = 'client-'.repeat(12) + 'web'
  for (const item of board.columns.build) item.repository = repository
  await page.route('**/api/board', (route) => route.fulfill({ json: board }))
  await page.setViewportSize({ width: 1024, height: 660 })
  await page.goto(`${served.url}/tickets?lanes=repository`)
  const build = column(page, 'Build')
  const item = card(build, 'CF-2', repository)
  await expect(item).toContainText(repository, { timeout: TIMEOUT })
  await page.evaluate(() => document.fonts.ready.then(() => true))
  expect(await build.evaluate((node) => node.scrollWidth - node.clientWidth)).toBeLessThan(2)
})
