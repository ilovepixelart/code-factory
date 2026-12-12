// CF-338: the rules of docs/ui.md a person meets on the served board, each named for its rule;
// reading over the api sample state, changing over the writes sample state.

import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { Locator, Page } from '@playwright/test'
import { STAGE_LABELS } from '../../src/lib/board'
import {
  PRIMARY,
  TIMEOUT,
  box,
  card,
  expect,
  git,
  seedInbox,
  seedMemory,
  present,
  seedSession,
  settle,
  sidebar,
  test,
  boardLoaded,
  type Served,
} from './fixtures'

function column(page: Page, label: string) {
  return page.getByRole('region', { name: label, exact: true })
}

async function board(page: Page, served: Served): Promise<void> {
  await page.goto(`${served.url}/tickets`)
  await boardLoaded(page)
}

const STAGE_NAME = new RegExp(`^(${Object.values(STAGE_LABELS).join('|')})$`)

/** The widths of the board's open columns, and whether the board scrolls sideways. */
async function layout(page: Page) {
  const columns = page.getByRole('region', { name: STAGE_NAME })
  const open = columns.filter({
    has: page.getByRole('heading').getByRole('button', { expanded: true }),
  })
  return {
    widths: await open.evaluateAll((all) => all.map((c) => c.getBoundingClientRect().width)),
    // The columns' shared parent is the area that pans sideways.
    pans: await columns.evaluateAll((all) => {
      const pan = all[0]?.parentElement
      return pan ? pan.scrollWidth > pan.clientWidth : false
    }),
  }
}

test('e2e_columns_share_the_width_equally_from_a_256_px_floor', async ({ api, page }) => {
  await board(page, api)
  // Empty columns fold by default; open them, last first, so every column takes a share.
  const folded = page.getByRole('main').getByRole('button', { name: STAGE_NAME, expanded: false })
  for (const fold of (await folded.all()).reverse()) await fold.click()
  await expect(folded).toHaveCount(0)
  const wide = await layout(page)
  await page.setViewportSize({ width: 900, height: 700 })
  await expect.poll(async () => (await layout(page)).pans).toBe(true)
  const narrow = await layout(page)

  expect(wide.widths.length).toBeGreaterThan(1)
  expect(Math.max(...wide.widths) - Math.min(...wide.widths)).toBeLessThan(1)
  expect(Math.min(...wide.widths)).toBeGreaterThan(256)
  expect(wide.pans).toBe(false)
  expect(narrow.widths.map(Math.round)).toStrictEqual(narrow.widths.map(() => 256))
})

/** A card's right edge, its column's width, and its body's padding and text width. */
async function cardBoxes(scope: Locator) {
  return scope.evaluate((card) => {
    const body = card.querySelector('[data-js-card-body]')
    if (!body) throw new Error('the card has no body')
    const s = getComputedStyle(body)
    const outer = card.getBoundingClientRect()
    const column = card.closest('[data-js-column]')?.getBoundingClientRect().width ?? 0
    const text = body.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)
    return { right: outer.right, column, text, padding: parseFloat(s.paddingRight) }
  })
}

test('e2e_a_card_gives_12_px_more_of_its_column_to_its_text', async ({ api, page }) => {
  await board(page, api)
  const { column: width, text } = await cardBoxes(card(page, 'CF-2'))

  // On main a column holds a card's text in its width less 51 px: column border 2, list inset
  // 8, scrollbar gutter 11, card border 2, card padding 28.
  expect(width - text).toBeLessThanOrEqual(51 - 12)
})

test('e2e_the_priority_sits_against_the_cards_right_edge', async ({ api, page }) => {
  await board(page, api)
  const high = card(page, 'CF-2')
  const priority = high.getByText('High', { exact: true })
  const [outer, mark] = [await cardBoxes(high), await box(priority)]

  // The card's 1 px border, then its body padding.
  expect(outer.right - (mark.x + mark.width)).toBeLessThanOrEqual(outer.padding + 1)
})

test('e2e_a_column_scrollbar_is_thin_against_its_cards_and_shows_only_on_hover', async ({
  api,
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 480 })
  await board(page, api)
  const spec = column(page, 'Spec')
  const tickets = spec.getByRole('list', { name: 'Spec tickets', exact: true })
  // eslint-disable-next-line playwright/no-raw-locators -- the overlay scrollbar is presentational
  const scrollbar = spec.locator('[data-slot="scroll-area-scrollbar"]')
  await page.mouse.move(1, 1)
  await expect(scrollbar).toBeHidden()
  const before = await box(tickets)
  await tickets.hover({ position: { x: 10, y: 10 } })
  await expect(scrollbar).toBeVisible()
  const bar = await box(scrollbar)
  expect(bar.width).toBeGreaterThan(0)
  expect(bar.width).toBeLessThanOrEqual(10)
  expect((await box(tickets)).width).toBe(before.width)
  await page.mouse.wheel(0, 160)
  await expect.poll(async () => (await box(tickets)).y).toBeLessThan(before.y)
  await page.mouse.move(1, 1)
  await expect(scrollbar).toBeHidden()
})

test('e2e_enter_on_a_card_title_opens_its_panel', async ({ api, page }) => {
  await board(page, api)
  const title = card(page, 'CF-2').getByRole('link', { name: 'A bug in flight' })
  await title.focus()
  await expect(title).toBeFocused()

  await page.keyboard.press('Enter')

  await expect(page.getByRole('dialog').getByRole('textbox', { name: 'Title' })).toHaveValue(
    'A bug in flight',
  )
  expect(new URL(page.url()).pathname).toBe('/tickets')
})

test('e2e_a_middle_click_on_a_card_title_opens_its_page_in_a_new_tab', async ({ api, page }) => {
  await board(page, api)
  const title = card(page, 'CF-2').getByRole('link', { name: 'A bug in flight' })

  const [opened] = await Promise.all([
    page.context().waitForEvent('page', { timeout: TIMEOUT }),
    title.click({ button: 'middle' }),
  ])

  await expect(opened).toHaveURL(`${api.url}/tickets/sample/CF-2`)
  await expect(opened.getByRole('main').getByRole('textbox', { name: 'Title' })).toHaveValue(
    'A bug in flight',
  )
  expect(new URL(page.url()).pathname).toBe('/tickets')
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

test('e2e_cmd_k_opens_the_command_menu_even_from_a_field', async ({ api, page }) => {
  await page.goto(`${api.url}/tickets/sample/CF-2`)
  const field = page.getByRole('main').getByRole('textbox', { name: 'Title' })
  await field.focus()
  await expect(field).toBeFocused()

  await page.keyboard.press('ControlOrMeta+k')

  await expect(page.getByRole('dialog', { name: 'Command menu' })).toBeVisible()
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeFocused()
})

test('e2e_no_shortcut_fires_while_the_person_types', async ({ api, page }) => {
  await board(page, api)
  const box = page.getByRole('searchbox', { name: 'Filter cards' })
  await box.click()

  await page.keyboard.type('gs?[n/')

  await expect(box).toHaveValue('gs?[n/')
  await expect(box).toBeFocused()
  expect(new URL(page.url()).pathname).toBe('/tickets')
  await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeHidden()
  await expect(sidebar(page)).toHaveAttribute('data-state', 'expanded')
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

// On a phone the sidebar is a sheet the header's trigger opens (shadcn-vue's Sidebar).
test('e2e_on_a_phone_the_sidebar_opens_as_a_sheet_with_every_page_link', async ({ api, page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await board(page, api)
  const links = page.getByRole('navigation', { name: 'Pages' })
  await expect(links).toBeHidden()
  await page.getByRole('button', { name: 'Toggle sidebar' }).click()
  const sheet = page.getByRole('dialog', { name: 'Sidebar' })

  await expect(sheet.getByRole('navigation', { name: 'Pages' })).toBeVisible()
  const navigation = sheet.getByRole('navigation', { name: 'Pages' })
  for (const name of [
    'Tickets',
    'Inbox',
    'Sessions',
    'Agents',
    'Team',
    'Analytics',
    'Archive',
    'Memory',
  ]) {
    await expect(navigation.getByRole('link', { name, exact: true })).toBeInViewport({ ratio: 1 })
  }
  await expect(sheet.getByRole('button', { name: 'Choose a repository' })).toBeVisible()
  await expect(sheet.getByRole('button', { name: /^(Dark|Light) theme$/ })).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('e2e_on_a_phone_the_current_page_link_is_in_view_in_the_navigation', async ({ api, page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${api.url}/team`)
  await page.getByRole('button', { name: 'Toggle sidebar' }).click()
  const links = page.getByRole('dialog', { name: 'Sidebar' }).getByRole('navigation')
  const current = links.getByRole('link', { name: 'Team', exact: true })
  await expect(current).toHaveAttribute('aria-current', 'page')

  await expect(current).toBeInViewport({ ratio: 1 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('e2e_the_theme_button_is_named_by_the_words_it_shows', async ({ api, page }) => {
  await board(page, api)
  const shown = page.getByRole('button', { name: 'Dark theme', exact: true })

  await expect(shown).toHaveText('Dark theme')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Toggle sidebar' }).click()
  await expect(
    page.getByRole('dialog', { name: 'Sidebar' }).getByRole('button', { name: 'Dark theme' }),
  ).toBeVisible()
})

test('e2e_n_opens_exactly_one_new_ticket_dialog_on_the_team_page_and_the_board', async ({
  api,
  page,
}) => {
  await page.goto(`${api.url}/team`)
  await expect(page.getByRole('heading', { name: 'Team', level: 1 })).toBeVisible({
    timeout: TIMEOUT,
  })
  await page.keyboard.press('n')
  await expect(page.getByRole('dialog', { name: 'New ticket' })).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)

  await board(page, api)
  await page.keyboard.press('n')

  await expect(page.getByRole('dialog', { name: 'New ticket' })).toHaveCount(1)
})

// The logo is the product's mark, the same size in the open and the folded sidebar, and the
// favicon is the file the page links.
test('e2e_the_logo_is_the_mark_in_the_open_and_the_folded_sidebar', async ({ api, page }) => {
  await board(page, api)
  const logo = page.getByRole('button', { name: 'Choose a repository' })
  const mark = logo.getByTestId('app-mark')
  await expect(logo.getByText('Code Factory', { exact: true })).toBeVisible()
  const open = await box(mark)
  await page.getByRole('button', { name: 'Toggle sidebar' }).click()
  await expect(sidebar(page)).toHaveAttribute('data-state', 'collapsed')
  await settle(page)
  const folded = await box(mark)

  expect(open.width).toBeGreaterThan(0)
  expect([folded.width, folded.height]).toStrictEqual([open.width, open.height])
  expect(
    await page.evaluate(() => document.querySelector('link[rel="icon"]')?.getAttribute('href')),
  ).toBe('/favicon.svg')
})

test('e2e_subagent_work_is_nested_under_its_subagent_and_labelled', async ({ served, page }) => {
  seedSession(served, 's-sub', Date.now() / 1000 - 10, [
    { hook_event_name: 'SessionStart', cwd: '/work/sample' },
    { hook_event_name: 'UserPromptSubmit', at: 1, prompt: 'Find the files' },
    { hook_event_name: 'PreToolUse', at: 2, tool_name: 'Task', tool_use_id: 'task' },
    { hook_event_name: 'SubagentStart', at: 3, agent_id: 'a1', agent_type: 'Explore' },
    {
      hook_event_name: 'PreToolUse',
      at: 4,
      agent_id: 'a1',
      tool_name: 'Glob',
      tool_use_id: 'glob',
      tool_input: { pattern: '*.py' },
    },
    {
      hook_event_name: 'PostToolUse',
      at: 5,
      agent_id: 'a1',
      tool_name: 'Glob',
      tool_use_id: 'glob',
    },
  ])
  await page.goto(`${served.url}/sessions/s-sub`)
  const entries = page.getByRole('list', { name: 'Entries of turn 1', exact: true })
  const group = entries.getByRole('group', { name: 'Subagent Explore a1' })
  await expect(group).toBeVisible()
  await group.getByTestId('agent-name').click()
  const glob = group.getByRole('listitem').filter({ hasText: 'Glob' })
  const task = entries.getByRole('listitem').filter({ hasText: 'Task' })
  const at = (row: typeof glob) => box(row.getByText(/^\d{2}:\d{2}:\d{2}$/))
  const [nested, main] = await Promise.all([at(glob), at(task)])

  await expect(group).toContainText('Explore')
  await expect(group.getByRole('listitem').filter({ hasText: 'Task' })).toHaveCount(0)
  expect(nested.x).toBeGreaterThan(main.x)
})

test('e2e_attention_is_cleared_by_a_state_change_in_the_ledger_never_by_opening_the_page', async ({
  page,
  served,
}) => {
  const begin = Date.now() / 1000 - 5
  const cwd = test.info().outputPath('sample')
  const tool = { cwd, tool_name: 'Edit', tool_use_id: 't3', tool_input: { file_path: 'app.py' } }
  seedSession(served, 's-block', begin, [
    { hook_event_name: 'SessionStart', cwd },
    { hook_event_name: 'PreToolUse', at: 1, ...tool },
    { hook_event_name: 'PermissionRequest', at: 2, ...tool },
  ])
  await page.goto(served.url)
  const blocked = page
    .getByRole('list', { name: 'Blocked sessions' })
    .getByRole('link', { name: 'Open session s-block' })
  await blocked.click()
  await expect(page.getByRole('list', { name: 'Timeline' })).toBeVisible()
  await page.goto(`${served.url}/inbox`)
  await expect(page.getByRole('region', { name: 'Waiting sessions' })).toContainText('s-block')
  await page.goto(served.url)
  await expect(blocked).toBeVisible()
  seedSession(served, 's-block', begin, [{ hook_event_name: 'PostToolUse', at: 3, ...tool }])
  await expect(page.getByRole('link', { name: 'Session s-block', exact: true })).toBeVisible()
  await expect(blocked).toHaveCount(0)
})

test('e2e_a_manual_fold_is_dropped_once_the_card_count_crosses_zero', async ({
  served,
  writesBoard,
}) => {
  const merged = column(writesBoard, 'Merged')
  const archived = async (value: string) => {
    const result = await served.api('PATCH', '/api/tickets/sample/CF-5', { archived: value })
    expect(result.status, JSON.stringify(result.json)).toBe(200)
  }
  await expect(card(merged, 'CF-5')).toBeVisible()
  await merged.getByRole('button', { name: 'Merged', exact: true }).click()
  await expect(merged).toHaveAttribute('data-collapsed')
  await archived('true')
  await expect(merged).toHaveAttribute('data-count', '0')
  await archived('')
  await expect(merged).toHaveAttribute('data-count', '1')
  await expect(merged).not.toHaveAttribute('data-collapsed')
})

test('e2e_the_changes_show_at_most_400_lines', async ({ served, writesBoard }) => {
  const root = test.info().outputPath('sample')
  mkdirSync(root, { recursive: true })
  git(root, 'init', '-b', 'main')
  git(root, 'commit', '--allow-empty', '-m', 'Initial commit')
  served.command(['halt'])
  served.command(['track', root])
  git(root, 'checkout', '-q', '-b', 'feat/CF-2')
  const lines = Array.from({ length: 450 }, (_, n) => `line ${String(n + 1)}`)
  writeFileSync(join(root, 'long.txt'), `${lines.join('\n')}\n`)
  git(root, 'add', 'long.txt')
  git(root, 'commit', '-q', '-m', 'Long')
  git(root, 'checkout', '-q', 'main')
  expect(
    (await served.api('PATCH', '/api/tickets/sample/CF-2', { branch: 'feat/CF-2' })).status,
  ).toBe(200)

  await writesBoard.goto(`${served.url}/tickets/sample/CF-2`)
  const changes = writesBoard.getByRole('region', { name: /^Changes/ })
  const rows = changes
    .getByRole('table', { name: 'long.txt' })
    .getByRole('row')
    .filter({ has: writesBoard.getByRole('cell') })

  await expect(rows).toHaveCount(400)
  const texts = await rows.allTextContents()
  expect(texts[0]).toContain('line 1')
  expect(texts.at(-1)).toContain('line 400')
  await expect(changes.getByText('cut at 400 lines')).toBeVisible()
})

test('e2e_a_refused_link_shows_its_reason_in_the_picker', async ({ served, writesBoard }) => {
  await writesBoard.goto(`${served.url}/tickets/sample/CF-1`)
  const section = writesBoard.getByRole('region', { name: 'Links' })
  await section.getByRole('list', { name: 'Children' }).getByText('CF-3').waitFor()
  await section.getByRole('button', { name: 'Link a ticket' }).click()
  await section
    .getByRole('group', { name: 'Link kind' })
    .getByRole('button', { name: 'Parent' })
    .click()
  const find = section.getByRole('combobox', { name: 'Find a ticket by id or title' })
  await find.fill('Worked on main')
  await expect(writesBoard.getByRole('option', { name: /CF-3/ })).toBeVisible()

  await find.press('ArrowDown')
  await find.press('Enter')

  await expect(section.getByText('parent CF-3 would make a loop')).toBeVisible()
  await expect(writesBoard.getByRole('option', { name: /CF-3/ })).toBeVisible()
  expect((await served.fields('CF-1')).parent ?? '').toBe('')
})

test('e2e_a_released_ticket_is_dated_by_its_release_notes_and_has_no_restore', async ({
  served,
  writesBoard,
}) => {
  seedInbox(served, {
    ticket: 'CF-2',
    release: { version: '1.0.0', at: '2025-03-15T12:00:00Z' },
  })

  await writesBoard.goto(`${served.url}/archive`)
  const table = writesBoard.getByRole('table')
  const archived = (id: string) =>
    table.getByRole('row').filter({ has: writesBoard.getByRole('cell', { name: id, exact: true }) })
  const row = archived('CF-2')
  await expect(row).toBeVisible()
  const handArchived = archived('CF-4')

  await expect(handArchived.getByRole('button', { name: 'Restore CF-4' })).toHaveCount(1)
  await expect(row).toContainText('15 Mar 2025')
  await expect(row.getByRole('button', { name: 'Restore CF-2' })).toHaveCount(0)
  await board(writesBoard, served)
  await expect(card(writesBoard, 'CF-1')).toBeVisible()
  await expect(card(writesBoard, 'CF-2')).toHaveCount(0)
})

async function memoryPage(page: Page, served: Served) {
  const day = new Date().toISOString().slice(0, 10)
  const [small, twice] = seedMemory(served, [
    {
      day,
      kind: 'rule',
      statement: 'Keep every rule small',
      source: 'conversation',
      why: 'Small rules are read',
    },
    { day, kind: 'lesson', statement: 'Run the gate once', source: 'CF-2', why: 'It cost a run' },
  ])
  await page.goto(`${served.url}/memory`)
  await page
    .getByRole('region', { name: /^Core\b/ })
    .getByRole('listitem', { name: 'Run the gate once' })
    .waitFor({ timeout: TIMEOUT })
  return { smallId: present(small, 'the rule'), twiceId: present(twice, 'the lesson') }
}

test('e2e_a_memory_entry_is_edited_in_place', async ({ served, writesBoard }) => {
  const { smallId } = await memoryPage(writesBoard, served)
  const small = writesBoard.getByRole('listitem', { name: 'Keep every rule small' })
  // An entry is a closed row; opening it shows its actions (CF-1171).
  await small.getByText('Keep every rule small').click()
  await small.getByRole('button', { name: 'Edit' }).click()
  const form = writesBoard.getByRole('form', { name: 'Edit the entry' })
  await form.getByRole('textbox', { name: 'Statement' }).fill('Keep every rule short')

  await form.getByRole('button', { name: 'Save and mark reviewed' }).click()

  await expect(
    writesBoard
      .getByRole('region', { name: /^Core\b/ })
      .getByRole('listitem', { name: 'Keep every rule short' }),
  ).toBeVisible()
  expect((await served.api('GET', `/api/memory/sample/${smallId}`)).json).toMatchObject({
    statement: 'Keep every rule short',
  })
})

test('e2e_a_memory_entry_is_merged_into_another_in_place', async ({ served, writesBoard }) => {
  const { smallId, twiceId } = await memoryPage(writesBoard, served)
  const twice = writesBoard.getByRole('listitem', { name: 'Run the gate once' })
  await twice.getByText('Run the gate once').click()
  await twice.getByRole('button', { name: 'Merge' }).click()
  const form = twice.getByRole('form', { name: 'Merge the entry' })
  await form.getByLabel('Merge into').selectOption({ label: 'Keep every rule small' })

  await form.getByRole('button', { name: 'Merge' }).click()

  const history = writesBoard.getByRole('region', { name: /^History\b/ })
  await history.getByRole('button', { name: 'Show' }).click()
  const merged = history.getByRole('listitem', { name: 'Run the gate once' })
  await expect(merged).toContainText(/merged\s*into "Keep every rule small"/)
  await expect(
    writesBoard.getByRole('region', { name: /^Core\b/ }).getByRole('listitem', {
      name: 'Run the gate once',
    }),
  ).toHaveCount(0)
  expect((await served.api('GET', '/api/memory')).json).toMatchObject({
    retired: [{ id: twiceId, merged_into: smallId }],
  })
})

test('e2e_the_inbox_lists_the_longest_wait_first_with_the_one_primary_button', async ({
  served,
  writesBoard,
}) => {
  seedInbox(served, { ticket: 'CF-2', question: { text: 'Which colour for CF-2?' } })
  seedInbox(served, { ticket: 'CF-1', question: { text: 'Which size?' } })

  await writesBoard.goto(`${served.url}/inbox`)
  const questions = writesBoard.getByRole('region', { name: 'Questions' })
  const rows = questions.getByRole('listitem')
  await expect(rows).toHaveText([/Which colour for CF-2\?/, /Which size\?/])
  const colour = rows.filter({ hasText: 'Which colour for CF-2?' })
  const size = rows.filter({ hasText: 'Which size?' })
  const primaries = () =>
    writesBoard
      .getByRole('main')
      .getByRole('button')
      .evaluateAll((all, primary) => all.filter((b) => b.matches(primary)).length, PRIMARY)

  await expect(colour.getByRole('textbox')).toHaveAccessibleName('Answer to Which colour for CF-2?')
  await expect(size.getByRole('textbox')).toHaveAccessibleName('Answer to Which size?')
  await expect.poll(primaries).toBe(1)
  await expect(colour.getByRole('button', { name: 'Answer' })).toHaveAttribute(
    'data-variant',
    'default',
  )
  await expect(size.getByRole('button', { name: 'Answer' })).toHaveAttribute(
    'data-variant',
    'secondary',
  )
})

test('e2e_a_review_with_no_known_start_shows_no_age', async ({ served, writesBoard }) => {
  seedInbox(served, { ticket: 'CF-2', review: 'imported' })
  seedInbox(served, { ticket: 'CF-3', review: 'declared' })
  await writesBoard.goto(`${served.url}/inbox`)

  const reviews = writesBoard.getByRole('region', { name: 'Ready for review' })
  const imported = reviews.getByRole('listitem').filter({ hasText: 'A bug in flight' })
  const recorded = reviews.getByRole('listitem').filter({ hasText: 'Worked on main' })
  await expect(imported).toBeVisible()
  await expect(imported.locator('[title^="Waiting since"]')).toHaveCount(0)
  await expect(recorded.locator('[title^="Waiting since"]')).toBeVisible()
})

test('e2e_a_refused_answer_to_a_request_that_left_shows_the_reason', async ({ page, served }) => {
  const id = 'aaaaaaaaaaaa'
  seedInbox(served, { ticket: 'CF-2', permission: { id, summary: 'cargo test --workspace' } })
  await page.goto(`${served.url}/inbox`)
  const requests = page.getByRole('region', { name: 'Permission requests' })
  const request = requests.getByRole('listitem').filter({ hasText: 'cargo test --workspace' })
  await expect(request).toBeVisible({ timeout: TIMEOUT })

  // Withdraw after the click so a live refresh cannot erase the race this exercises.
  await page.route(`**/api/permissions/${id}/allow`, async (route) => {
    seedInbox(served, { ticket: 'CF-2', withdrawPermission: id })
    await route.continue()
  })
  await request.getByRole('button', { name: 'Allow' }).click()
  await expect(requests).toHaveCount(0)
  await expect(page.getByText('the agent stopped waiting for this answer')).toBeVisible()
})

// CF-438: a question answered after the Inbox listed it keeps its first answer.
test('e2e_a_second_answer_from_the_inbox_shows_why_and_keeps_the_first', async ({
  served,
  writesBoard,
}) => {
  seedInbox(served, { ticket: 'CF-1', question: { text: 'Which colour?' } })
  await writesBoard.goto(`${served.url}/inbox`)
  const box = writesBoard.getByRole('textbox', { name: 'Answer to Which colour?' })
  await box.fill('Red')

  const path = '/api/tickets/sample/CF-1'
  const elsewhere = await served.api('POST', `${path}/answers`, {
    document: '',
    index: 0,
    question: 'Which colour?',
    answer: 'Blue',
  })
  expect(elsewhere.status).toBe(200)
  await box.press('Enter')

  await expect(writesBoard.getByText('Which colour? is already answered: Blue')).toBeVisible()
  expect((await served.api('GET', path)).json).toMatchObject({
    questions: [{ text: 'Which colour?', answer: 'Blue' }],
  })
})

test('e2e_a_repository_name_in_a_url_path_is_percent_encoded', async ({ served, writesBoard }) => {
  const other = test.info().outputPath('r#x')
  mkdirSync(other, { recursive: true })
  git(other, 'init', '-b', 'main')
  git(other, 'commit', '--allow-empty', '-m', 'Start')
  served.command(['halt'])
  served.command(['track', other])
  const created = await served.api('POST', '/api/tickets', {
    repository: 'r#x',
    title: 'Hash folder',
  })
  expect(created.status, JSON.stringify(created.json)).toBe(201)
  const { id } = created.json as { id: string }
  const path = `/tickets/r%23x/${id}`
  const hashed = card(writesBoard, id, 'r#x')
  await writesBoard.reload()
  const title = hashed.getByRole('link', { name: 'Hash folder' })
  await expect(title).toHaveAttribute('href', path)

  await writesBoard.goto(served.url + path)
  const field = writesBoard.getByRole('main').getByRole('textbox', { name: 'Title' })
  await expect(field).toHaveValue('Hash folder')
  await field.fill('Hash folder renamed')
  await field.press('Tab')

  await expect
    .poll(async () => (await served.api('GET', `/api${path}`)).json)
    .toMatchObject({
      ticket: { title: 'Hash folder renamed' },
    })
})
