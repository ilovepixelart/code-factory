// Exercise Team presentation with typed snapshots and socket invalidations.
// Server grouping, deduplication and timing calculations belong to the team service tests.
import type { Locator, Page, WebSocketRoute } from '@playwright/test'
import type { TeamNow, TeamRow, Stage } from '../../src/lib/teamNow'
import { TIMEOUT, expect, test as base, useTheme } from './fixtures'
const now = Date.now() / 1000
function row(
  id: number,
  title: string,
  state: TeamRow['state'],
  kind: TeamRow['actor']['kind'],
  name: string,
  line: string,
  ago: number,
): TeamRow {
  const key = 'CF-' + String(id)
  return {
    key,
    ticket: { repository: 'sample', id: key, title },
    state,
    actor: { kind, name },
    line,
    since: now - ago,
    until: null,
    also: [],
    pull: null,
  }
}
function review(id = 70, title = 'Waits for review', number = 20, minutes = 30): TeamRow {
  const item = row(
    id,
    title,
    'waiting',
    'reviewer',
    'reviewer',
    'waiting for review pickup since #' + String(number) + ' opened',
    minutes * 60,
  )
  item.pull = {
    number,
    url: 'https://example.test/pull/' + String(number),
    gate: 'not_run',
    merge: 'open',
  }
  return item
}
function owner() {
  return row(1, 'Choice', 'owner', 'owner', 'you', '1 open question', 5)
}
function snapshot(): TeamNow {
  const stages: Stage[] = ['first_commit', 'pull_request', 'gate_pass', 'merged']
  return {
    now,
    today: now - 3600,
    cycle: { since: now - 86400, from: 'yesterday' },
    idle: [],
    paused: [],
    peek: {},
    counts: { needs_you: 0, working: 0, waiting: 0, done_today: 0, stale: 0 },
    groups: { needs_you: [], working: [], waiting: [], done_today: [], stale: [] },
    stages: stages.map((stage) => ({
      stage,
      today: { median: null, count: 0 },
      cycle: { median: null, count: 0 },
    })),
  }
}
function oneOfEach(data: TeamNow) {
  data.groups.needs_you = [owner()]
  data.groups.waiting = [review()]
  data.groups.working = [row(3, 'Work', 'working', 'session', 'ticket-worker', 'Edit src/a.rs', 40)]
  data.groups.done_today = [
    { ...row(80, 'Landed today', 'merged', 'board', 'board', 'merged', 3600), until: now },
  ]
}
const test = base.extend<{ data: TeamNow; refresh: () => Promise<void> }>({
  data: async ({ page }, use) => {
    const data = snapshot()
    await page.route('**/api/team/now', (route) => {
      for (const key of Object.keys(data.groups) as (keyof TeamNow['groups'])[])
        data.counts[key] = data.groups[key].length
      return route.fulfill({ json: data })
    })
    await use(data)
  },
  refresh: async ({ page }, use) => {
    const socket = Promise.withResolvers<WebSocketRoute>()
    await page.routeWebSocket('**/api/live', (route) => {
      socket.resolve(route)
      route.send(JSON.stringify({ type: 'ready' }))
    })
    await use(async () => {
      const connection = await socket.promise
      const refreshed = page.waitForResponse('**/api/team/now')
      connection.send(JSON.stringify({ type: 'views', group: 'work' }))
      await refreshed
    })
  },
})
function group(page: Page, title: string): Locator {
  return page.getByRole('region', { name: new RegExp('^' + title + '(?:\\s*,|$)') })
}
function rows(page: Page, title: string): Locator {
  return group(page, title)
    .getByRole('row')
    .filter({ has: page.getByRole('cell') })
}

test('team_groups_in_attention_order', async ({ api: served, page, data, refresh }) => {
  oneOfEach(data)

  await page.goto(`${served.url}/team`)

  const headings = page.getByRole('main').getByRole('heading', { level: 2 })
  await expect(headings).toHaveText(
    [
      'Today against this cycle',
      'Waiting on you, 1',
      'Waiting, 1',
      'Working, 1',
      'Done today, 1',
      'Stale, 0',
    ],
    { timeout: TIMEOUT },
  )
  await expect(rows(page, 'Waiting on you')).toHaveCount(1)
  await expect(
    group(page, 'Waiting on you').getByRole('link', { name: /Open the Inbox/ }),
  ).toHaveAttribute('href', '/inbox')
  data.groups = snapshot().groups
  await refresh()
  await expect(headings).toHaveText([
    'Today against this cycle',
    'Waiting on you, 0',
    'Waiting, 0',
    'Working, 0',
    'Done today, 0',
    'Stale, 0',
  ])
  for (const empty of [
    'No team requests here',
    'Nothing waits',
    'Nobody is working',
    'Nothing merged today',
    'Nothing is stale',
  ]) {
    await expect(page.getByText(empty, { exact: true })).toBeVisible()
  }
  await expect(page).toHaveTitle(/Team/)
})

// CF-1209: while no ticket reached a stage today or this cycle the strip is one line, not four
// tiles; with one it is the tiles.
test('team_strip_is_one_line_with_nothing_to_show', async ({
  api: served,
  page,
  data,
  refresh,
}) => {
  await page.goto(`${served.url}/team`)

  const strip = page.getByRole('region', { name: 'Today against this cycle' })
  await expect(strip.getByText('No ticket reached a stage today or this cycle.')).toBeVisible({
    timeout: TIMEOUT,
  })
  await expect(strip.getByRole('list', { name: 'Stage times' })).toHaveCount(0)

  data.stages[3] = {
    stage: 'merged',
    today: { median: 3600, count: 1 },
    cycle: { median: 3600, count: 1 },
  }
  await refresh()
  await expect(strip.getByRole('list', { name: 'Stage times' }).getByRole('listitem')).toHaveCount(
    4,
    { timeout: TIMEOUT },
  )
  await expect(strip.getByText('No ticket reached a stage today or this cycle.')).toHaveCount(0)
})

// CF-1209: a ticket the owner must answer whose land job also died is one row, in Waiting on you, the
// dead job its second line; Stale holds no row of it.
test('team_ticket_in_two_states_is_one_row', async ({ api: served, page, data }) => {
  const item = owner()
  item.also = [
    row(1, 'Choice', 'stale', 'board', 'board land', 'landing; its process has ended', 1200),
  ]
  data.groups.needs_you = [item]
  await page.goto(`${served.url}/team`)

  await expect(rows(page, 'Waiting on you')).toHaveText(
    [
      /^Waiting on you\s*CF-1\s*.*you\s*1 open question\s*also stale 20m: board land, landing; its process has ended\s*\d+s$/,
    ],
    { timeout: TIMEOUT },
  )
  await expect(rows(page, 'Stale')).toHaveCount(0)
  await expect(rows(page, 'Waiting on you')).toHaveCount(1)
})

// CF-1209, CF-1197: a group holds 10 rows a page under its own prefix, the next page a link.
test('team_group_pages_ten_rows', async ({ api: served, page, data }) => {
  data.groups.waiting = Array.from({ length: 12 }, (_, i) =>
    review(101 + i, 'Review ' + String(i + 1), i + 1, 59 - i),
  )
  await page.goto(`${served.url}/team`)

  const waiting = group(page, 'Waiting')
  await expect(waiting.getByRole('heading', { level: 2 })).toHaveText('Waiting, 12', {
    timeout: TIMEOUT,
  })
  await expect(rows(page, 'Waiting').getByRole('link', { name: /^CF-/ })).toHaveText(
    ['101', '102', '103', '104', '105', '106', '107', '108', '109', '110'].map((n) => `CF-${n}`),
  )
  const pages = waiting.getByRole('navigation', { name: 'Pages of waiting' })
  await expect(pages.getByTestId('page-range')).toHaveText('1 to 10 of 12')
  await expect(page.getByRole('navigation', { name: 'Pages of needs you' })).toHaveCount(0)

  await pages.getByRole('link', { name: /Next/ }).click()

  await expect(page).toHaveURL(/\/team\?waiting_page=2$/)
  await expect(rows(page, 'Waiting').getByRole('link', { name: /^CF-/ })).toHaveText([
    'CF-111',
    'CF-112',
  ])
  await expect(pages.getByTestId('page-range')).toHaveText('11 to 12 of 12')
})

// CF-1162-R2, CF-1162-R3, CF-1233
test('team_lists_every_kind_of_worker', async ({ api: served, page, data }) => {
  data.groups.working = [
    row(3, 'Declared', 'working', 'agent', 'builder', 'build run', 40),
    row(60, 'Lands', 'working', 'board', 'board land', 'landing', 30),
    row(2, 'Edit', 'working', 'session', 'ticket-worker e41d', 'Edit src/a.rs', 20),
  ]
  data.idle = ['writer']
  data.paused = ['muse']
  await page.goto(`${served.url}/team`)

  const working = rows(page, 'Working')
  await expect(working).toHaveText(
    [
      /^Working\s*CF-3\s*Declared\s*builder\s*build run\s*\d+s$/,
      /^Working\s*CF-60\s*Lands\s*board land\s*landing\s*\d+s$/,
      /ticket-worker e41d\s*Edit src\/a\.rs\s*20s$/,
    ],
    { timeout: TIMEOUT },
  )
  await expect(working.getByRole('link', { name: 'CF-3' })).toHaveAttribute(
    'href',
    '/tickets/sample/CF-3',
  )
  await expect(group(page, 'Working')).toContainText('Idle: writer')
  await expect(group(page, 'Working')).not.toContainText('Idle: writer, muse')
  await expect(group(page, 'Working')).toContainText('Paused: muse')
})

// CF-1162-R4, CF-1162-R9
test('team_typed_waits_oldest_first', async ({ api: served, page, data }) => {
  const conflict = review(80, 'Conflicts', 21, 9)
  conflict.actor = { kind: 'agent', name: 'build agent' }
  conflict.line = 'conflicts with main'
  conflict.pull = {
    number: 21,
    url: 'https://example.test/pull/21',
    gate: 'not_run',
    merge: 'conflict',
  }
  data.groups.waiting = [review(), conflict]
  await page.goto(`${served.url}/team`)

  const waiting = rows(page, 'Waiting')
  await expect(waiting).toHaveText(
    [
      /^Waiting\s*CF-70\s*Waits for review\s*reviewer\s*waiting for review pickup since #20 opened\s*#20\s*checks not run\s*30m$/,
      /^Waiting\s*CF-80\s*Conflicts\s*build agent\s*conflicts with main\s*#21\s*conflict\s*9m$/,
    ],
    { timeout: TIMEOUT },
  )
  await expect(waiting.getByRole('link', { name: '#20' })).toHaveAttribute(
    'href',
    'https://example.test/pull/20',
  )
})

// CF-1162-R5, CF-1193-R4: the owner's decisions need the owner; stale work sits in its own group,
// below every live one.
test('team_stale_rows_sit_below_live_work', async ({ api: served, page, data }) => {
  data.groups.needs_you = [owner()]
  data.groups.stale = [
    row(2, 'Lands', 'stale', 'board', 'board land', 'landing; its process has ended', 2700),
    row(3, 'Declared', 'stale', 'agent', 'builder', 'build run; its process has ended', 1800),
  ]
  await page.goto(`${served.url}/team`)

  await expect(rows(page, 'Waiting on you')).toHaveText(
    [/^Waiting on you\s*CF-1\s*.*you\s*1 open question\s*\d+s$/],
    { timeout: TIMEOUT },
  )
  await expect(rows(page, 'Stale')).toHaveText([
    /^Stale\s*CF-2\s*.*board land\s*landing; its process has ended\s*45m$/,
    /^Stale\s*CF-3\s*Declared\s*builder\s*build run; its process has ended\s*30m$/,
  ])
  await expect(rows(page, 'Working')).toHaveCount(0)
  const headings = await page.getByRole('main').getByRole('heading', { level: 2 }).allTextContents()
  expect(headings.at(-1)).toBe('Stale, 2')
})

// CF-1162-R7
test('team_stage_times_today_against_cycle', async ({ api: served, page, data }) => {
  data.stages[3] = {
    stage: 'merged',
    today: { median: 3660, count: 2 },
    cycle: { median: 7200, count: 3 },
  }
  await page.goto(`${served.url}/team`)

  const strip = page.getByRole('list', { name: 'Stage times' }).getByRole('listitem')
  // Nearest-rank medians: 1h of 1h and 3h today, 2h of 1h, 2h and 3h this cycle.
  await expect(strip).toHaveText(
    [
      /^Filed to first commit/,
      /^to pull request\s*none today\s*no cycle median\s*0 today, 0 this cycle$/,
      /^to checks pass\s*none today\s*no cycle median\s*0 today, 0 this cycle$/,
      /^to merge\s*1h\s*cycle 2h, 59m under\s*2 today, 3 this cycle$/,
    ],
    { timeout: TIMEOUT },
  )
})

// CF-1162-R8
test('team_peek_shows_timeline_and_events', async ({ api: served, page, data, refresh }) => {
  data.groups.waiting = [review()]
  data.peek['sample/CF-70'] = {
    type: 'feature',
    column: 'review',
    milestones: [
      { stage: 'filed', at: now - 7200, cycle: null },
      { stage: 'first_commit', at: now, cycle: null },
      { stage: 'pull_request', at: now - 1800, cycle: 5400 },
      { stage: 'gate_pass', at: null, cycle: null },
      { stage: 'merged', at: null, cycle: null },
    ],
    events: [
      { at: now - 1800, words: 'Pull request opened (https://example.test/pull/20)' },
      { at: now - 7200, words: 'Created' },
    ],
  }
  await page.goto(`${served.url}/team`)
  const pick = rows(page, 'Waiting').getByRole('button', { name: 'Waits for review' })
  await pick.click({ timeout: TIMEOUT })

  const peek = page.getByRole('complementary', { name: 'Waits for review' })
  const miles = peek.getByRole('list', { name: 'Stage times from filing' }).getByRole('listitem')
  await expect(miles).toHaveText([
    /^Filed\s*\d\d:\d\d · 0s/,
    /^First commit\s*\d\d:\d\d · 2h/,
    /^Pull request\s*\d\d:\d\d · 1.5h\s*cycle 1.5h/,
    /^Checks pass\s*not yet · 2h so far/,
    /^Merged\s*not yet · 2h so far/,
  ])
  await expect(peek.getByRole('list', { name: 'Last events' }).getByRole('listitem')).toHaveText([
    /Pull request opened \(https:\/\/example\.test\/pull\/20\)/,
    /Created/,
  ])
  // The next read keeps the row selected.
  await refresh()
  await expect(pick).toHaveAttribute('aria-pressed', 'true')
  await expect(peek).toBeVisible()

  await page.keyboard.press('Escape')

  await expect(peek).toHaveCount(0)
  await expect(pick).toHaveAttribute('aria-pressed', 'false')
})

// CF-1162-R10
test('team_page_design_rules', async ({ api: served, page, data }) => {
  oneOfEach(data)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${served.url}/team`)
  await expect(rows(page, 'Done today')).toHaveCount(1, { timeout: TIMEOUT })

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
  // Only the owner row calls for attention.
  const coloured = (title: string) =>
    rows(page, title).evaluateAll((items) =>
      items.map((item) =>
        Boolean(item.querySelector('[data-slot="badge"][data-variant="warning"]')),
      ),
    )
  expect(await coloured('Waiting on you')).toStrictEqual([true])
  for (const quiet of ['Waiting', 'Working', 'Done today']) {
    expect(await coloured(quiet), quiet).toStrictEqual([false])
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

// CF-1162-R11
test('team_shows_read_failure', async ({ api: served, page, data, refresh }) => {
  oneOfEach(data)
  await page.goto(`${served.url}/team`)
  await expect(rows(page, 'Waiting')).toHaveCount(1, { timeout: TIMEOUT })

  await page.route('**/api/team/now', (route) =>
    route.fulfill({
      status: 500,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'the ledger cannot be read' }),
    }),
  )

  await refresh()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('The Team page could not be read: the ledger cannot be read', {
    timeout: TIMEOUT,
  })
  await expect(alert).toContainText(/Showing the last read, at \d\d:\d\d\./)
  await expect(rows(page, 'Waiting')).toHaveCount(1)
})
