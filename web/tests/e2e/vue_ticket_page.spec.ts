// The ticket page over the PostgreSQL board sample. Changes and split also use a tracked Git repo.

import { captureDesign, card, expect, TIMEOUT, useTheme } from './fixtures'
import { test } from './tracked_board_fixture'

const TITLE = 'A bug in flight'
const TICKET = '/tickets/sample/CF-2'
const API = '/api' + TICKET

test('e2e_the_ticket_page_shows_a_ticket', async ({ served, writesBoard }) => {
  const edited = await served.api('PATCH', API, {
    description: 'Some **bold** words.',
    blocked_by: 'CF-1',
    budget: '3',
  })
  expect(edited.status).toBe(200)
  const comment = await served.api('POST', `${API}/comments`, { text: 'Looks right' })
  expect(comment.status).toBe(200)
  await writesBoard.reload()
  await card(writesBoard, 'CF-2').getByRole('link', { name: TITLE }).click()
  await writesBoard.getByRole('link', { name: 'Open as page' }).click()
  const crumbs = writesBoard.getByRole('navigation', { name: 'Breadcrumb' })
  const ticket = writesBoard.getByRole('form', { name: 'Edit ticket CF-2' })

  await expect(writesBoard).toHaveURL(served.url + TICKET)
  await expect(crumbs.getByRole('link', { name: 'Tickets' })).toHaveAttribute('href', '/tickets')
  await expect(crumbs.getByRole('heading')).toHaveText('CF-2')
  await expect(ticket.getByRole('textbox', { name: 'Title' })).toHaveValue(TITLE)
  await ticket.getByRole('button', { name: 'Budget', exact: true }).click()
  await expect(ticket.getByRole('textbox', { name: 'Budget' })).toHaveValue('3')
  await ticket.getByRole('button', { name: 'Blocked by', exact: true }).click()
  await expect(ticket.getByRole('textbox', { name: 'Blocked by' })).toHaveValue('CF-1')
  await ticket.getByRole('tab', { name: 'Preview', exact: true }).click()
  await expect(ticket.getByRole('strong').filter({ hasText: 'bold' })).toBeVisible()
  const blocker = ticket
    .getByRole('list', { name: 'Blocked by' })
    .getByRole('link')
    .filter({ hasText: 'CF-1' })
  await expect(blocker).toContainText('Specs written')
  await expect(blocker).toHaveAttribute('href', '/tickets/sample/CF-1')
  const guide = ticket.getByRole('button', { name: 'How to add documents' })
  await guide.press('Enter')
  await expect(guide).toHaveAttribute('aria-expanded', 'true')
  const documents = ticket.getByRole('region', { name: 'Documents', exact: true })
  await expect(documents.getByRole('list', { name: 'Available document names' })).toContainText(
    'requirements',
  )
  await expect(documents).toContainText('CF-2')
  await expect(documents).toContainText('write_document')
  await expect(documents).not.toContainText('.code-factory/tickets/')
  for (const words of [
    'Blocked by',
    'You commented',
    'Looks right',
    'Edited the description',
    'Set blocked by to CF-1',
  ]) {
    await expect(ticket, words).toContainText(words)
  }
})

test('e2e_a_missing_ticket_says_so', async ({ served, writesBoard }) => {
  await writesBoard.goto(`${served.url}/tickets/sample/CF-99`)
  await expect(writesBoard.getByText('No ticket CF-99')).toBeVisible()
})

test('e2e_the_ticket_activity_shows_the_newest_comment_first', async ({ served, writesBoard }) => {
  for (const text of [
    'Earlier comment for the activity test',
    'Latest comment for the activity test',
  ]) {
    const result = await served.api('POST', `${API}/comments`, { text })
    expect(result.status).toBe(200)
  }
  await writesBoard.goto(served.url + TICKET)

  const comments = writesBoard
    .getByRole('list', { name: 'Activity' })
    .getByRole('listitem')
    .filter({ hasText: 'comment for the activity test' })
  await expect(comments).toHaveText([
    /Latest comment for the activity test/,
    /Earlier comment for the activity test/,
  ])
})

// A title cleared and left is refused on the field and restored; the ticket stays readable.
test('e2e_a_cleared_title_is_refused_and_the_ticket_keeps_it', async ({ served, writesBoard }) => {
  await writesBoard.goto(served.url + TICKET)
  const ticket = writesBoard.getByRole('form', { name: 'Edit ticket CF-2' })
  const title = ticket.getByRole('textbox', { name: 'Title' })
  await expect(title).toHaveValue(TITLE, { timeout: TIMEOUT })

  await title.fill('   ')
  await title.press('Enter')

  await expect(ticket.getByRole('alert')).toHaveText('A ticket needs a title.')
  await expect(title).toHaveValue(TITLE)
  await expect(ticket.getByText('Not saved')).toBeVisible()
  expect((await served.fields('CF-2')).title).toBe(TITLE)
  await writesBoard.reload()
  await expect(
    writesBoard.getByRole('form', { name: 'Edit ticket CF-2' }).getByRole('textbox', {
      name: 'Title',
    }),
  ).toHaveValue(TITLE, { timeout: TIMEOUT })
})

// CF-471: the board's first answer lands while the ticket is still being read; the ticket's
// answer must still fill the form.
test('e2e_a_slow_ticket_answer_still_shows_its_title', async ({ browser, served }) => {
  const context = await browser.newContext()
  const page = await context.newPage()
  const boardAnswered = page.waitForResponse((r) => r.url().endsWith('/api/board'), {
    timeout: TIMEOUT,
  })
  await page.route(`**${API}`, async (route) => {
    await boardAnswered
    await route.continue()
  })
  await page.goto(served.url + TICKET)

  await expect(
    page.getByRole('form', { name: 'Edit ticket CF-2' }).getByRole('textbox', { name: 'Title' }),
  ).toHaveValue(TITLE, { timeout: TIMEOUT })
  await context.close()
})

// CF-836-R1: a ticket page longer than the window scrolls inside the window; the document
// itself never grows past it, so no empty band shows below the page once scrolled down. The
// branch brings the Changes section, whose heading holds screen-reader text near the page's end.
test('e2e_a_long_ticket_page_scrolls_inside_the_window', async ({ tracked, page }) => {
  await page.setViewportSize({ width: 1600, height: 500 })
  await page.goto(tracked.url + TICKET)
  const changes = page.getByRole('region', { name: /^Changes/ })
  const changedFile = changes.getByRole('table', { name: 'change.txt' })
  await expect(changedFile).toBeVisible({ timeout: TIMEOUT })
  await changedFile.scrollIntoViewIfNeeded()

  const heights = await page.evaluate(() => ({
    document: document.scrollingElement?.scrollHeight ?? 0,
    window: window.innerHeight,
    content: document.querySelector('[data-scroller]')?.scrollHeight ?? 0,
    scrolled: document.querySelector('[data-scroller]')?.scrollTop ?? 0,
  }))

  expect(heights.content).toBeGreaterThan(heights.window)
  expect(heights.document).toBe(heights.window)
  expect(heights.scrolled).toBeGreaterThan(0)
})

// CF-996-R4 (CF-996-A1): a split starts from the page, and its run shows among the ticket's runs.
test('e2e_a_split_is_started_from_the_ticket_page', async ({ tracked, page }) => {
  // The owner starts this one explicitly. Its hold keeps the automatic follower off it.
  const created = await tracked.api('POST', '/api/tickets', {
    repository: 'sample',
    title: 'Plan a rollout',
    blocked: 'Waiting for the owner to start a split',
  })
  expect(created.status, JSON.stringify(created.json)).toBe(201)
  const { id } = created.json as { id: string }
  const path = `/tickets/sample/${id}`
  await page.goto(tracked.url + path)
  await page.getByRole('button', { name: 'Split', exact: true }).click({ timeout: TIMEOUT })
  const split = page.getByRole('dialog', { name: 'Split ticket' })
  await expect(split.getByLabel('What to split this ticket into')).toBeFocused()
  await split.getByLabel('What to split this ticket into').fill('Two tickets, please.')

  const started = page.waitForResponse((response) => response.url().endsWith(`/api${path}/split`))
  await page.getByRole('button', { name: 'Start split' }).click()

  const response = await started
  expect(response.status(), await response.text()).toBe(201)
  await expect(split).toHaveCount(0)
  await expect(
    page.getByText(`Started a split of ${id}; its tickets appear under it as the run files them`),
  ).toBeVisible({ timeout: TIMEOUT })
  await expect(page.getByLabel('What to split this ticket into')).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Status' })).toContainText('Agent · Split')
  const running = page.getByRole('region', { name: /^Agent/ })
  await expect(running.getByText(/Iteration 1 on Split/)).toBeVisible()
  await running.getByRole('button', { name: 'Stop agent' }).click()
  await expect(running.getByRole('button', { name: 'Stop agent' })).toHaveCount(0)
})

// CF-996-R5 (CF-996-A2): a refusal stays with the editor and preserves the brief.
test('e2e_a_refused_split_shows_its_reason', async ({ served, writesBoard }) => {
  expect((await served.api('POST', '/api/agents/stop')).status).toBe(200)
  await writesBoard.goto(served.url + TICKET)
  await writesBoard.getByRole('button', { name: 'Split', exact: true }).click({ timeout: TIMEOUT })
  const split = writesBoard.getByRole('dialog', { name: 'Split ticket' })
  const field = split.getByLabel('What to split this ticket into')
  await field.fill('Two tickets, please.')

  const refused = writesBoard.waitForResponse((response) => response.url().endsWith(API + '/split'))
  await writesBoard.getByRole('button', { name: 'Start split' }).click()

  expect((await refused).status()).toBe(409)
  await expect(split.getByRole('alert').filter({ hasText: 'agents are stopped' })).toBeVisible()
  await expect(field).toHaveValue('Two tickets, please.')
})

test('split is a separate editor on a phone and Back returns to the parent ticket', async ({
  api,
  page,
}) => {
  const writes: string[] = []
  await page.route('**/api/tickets/*/*/split', (route) => {
    writes.push(route.request().method())
    return route.abort()
  })
  await page.setViewportSize({ width: 360, height: 600 })
  await page.goto(api.url + '/tickets')
  await useTheme(page, 'dark')
  await card(page, 'CF-2').click()
  const sheet = page.getByRole('dialog', { name: /CF-2$/ })
  const trigger = sheet.getByRole('button', { name: 'Split', exact: true })
  await trigger.click()
  const form = page.getByRole('dialog', { name: 'Split ticket' })
  const brief = form.getByLabel('What to split this ticket into')
  await expect(brief).toBeFocused()
  expect(await form.evaluate((el) => !!el.parentElement?.closest('form'))).toBe(false)
  const start = form.getByRole('button', { name: 'Start split' })
  await expect(start).toBeDisabled()
  await brief.fill('Separate the page update from the API change.')
  await expect(start).toBeInViewport()
  await captureDesign(page, 'ticket-split-mobile')
  await page.goBack()
  await expect(form).toHaveCount(0)
  await expect(trigger).toBeFocused()
  await trigger.click()
  await expect(brief).toHaveValue('Separate the page update from the API change.')
  await form.getByRole('button', { name: 'Cancel' }).click()
  await expect(trigger).toBeFocused()
  await trigger.click()
  await expect(brief).toHaveValue('')
  await page.keyboard.press('Escape')
  await expect(trigger).toBeFocused()
  expect(writes).toStrictEqual([])
})

test('ticket skills keep a draft across a failed save, folding and a changed list', async ({
  api,
  page,
}) => {
  const sent: unknown[] = []
  let reads = 0
  const lint = 'frontend:lint'
  const retired = 'frontend:before-merge'
  await page.route('**' + API + '/plugin-skills', (route) => {
    if (route.request().method() === 'GET') {
      reads++
      if (reads === 1)
        return route.fulfill({ status: 503, json: { detail: 'Skills temporarily unavailable.' } })
      const available = reads === 2 ? [lint, retired] : [lint]
      return route.fulfill({ json: { available, selected: null } })
    }
    sent.push(route.request().postDataJSON())
    return sent.length === 1
      ? route.fulfill({ status: 400, json: { detail: 'Skill list changed. Reopen the picker.' } })
      : route.fulfill({ json: { notice: 'Saved' } })
  })
  await page.setViewportSize({ width: 360, height: 600 })
  await page.goto(api.url + TICKET)
  await useTheme(page, 'dark')
  const picker = page.getByRole('button', { name: 'Plugin skills', exact: true })
  const save = page.getByRole('button', { name: 'Save ticket skills' })
  await picker.click()
  await expect(page.getByText('Skills temporarily unavailable.')).toBeVisible()
  await page.getByRole('button', { name: 'Read again' }).click()
  await page.getByRole('checkbox', { name: /Use repository defaults/ }).click()
  await page.getByRole('checkbox', { name: lint }).click()
  await save.click()
  await expect(page.getByText('Skill list changed. Reopen the picker.')).toBeVisible()
  await picker.click()
  await expect(page.getByText('Unsaved changes')).toBeVisible()
  await picker.click()
  await expect(page.getByText(/Unavailable skills/)).toContainText(retired)
  await expect(save).toBeDisabled()
  await picker.evaluate((el) => {
    el.scrollIntoView({ block: 'start' })
  })
  await captureDesign(page, 'ticket-skill-recovery')
  await page.getByRole('button', { name: 'Remove unavailable' }).click()
  await save.click()
  await expect(page.getByText('Saved for future runs.')).toBeVisible()
  await expect(save).toBeDisabled()
  expect(sent).toStrictEqual([{ selected: [retired] }, { selected: [] }])
})

test('requirement rows and long check names fit the ticket without sideways scrolling', async ({
  api,
  page,
}) => {
  const check = 'test_checkout_never_charges_a_second_time_when_the_provider_retries'
  const title =
    'Keep a pending payment intact if the provider sends a second delivery notification.'
  const source = await api.api('GET', API)
  expect(source.status).toBe(200)
  const table = `<table>
    <thead><tr><th>ID</th><th>Requirement</th><th>Named check</th></tr></thead>
    <tbody><tr><td>CF-2-R1</td><td>${title}</td><td><code>${check}</code></td></tr>
    <tr><td>CF-2-R2</td><td>Tell the buyer when a receipt is ready.</td><td>receipt_ready</td></tr></tbody>
    </table>`
  const documents = [{ stage: 'requirements', html: '<h2>Payments</h2>' + table }]
  await page.route('**' + API, (route) =>
    route.fulfill({ json: { ...(source.json as object), documents } }),
  )
  await page.setViewportSize({ width: 360, height: 600 })
  await page.goto(api.url + TICKET)
  const region = page.getByRole('region', { name: 'Documents', exact: true })
  const grid = region.getByRole('table')
  await expect(grid.getByRole('columnheader')).toHaveText(['ID', 'Requirement', 'Named check'])
  const identifier = grid.getByRole('cell', { name: check })
  await expect(identifier).toBeVisible()
  expect(
    await identifier.evaluate((cell) => {
      const range = cell.ownerDocument.createRange()
      range.selectNodeContents(cell)
      return range.toString()
    }),
  ).toBe(check)
  await expect(grid.getByRole('cell', { name: title })).toBeVisible()
  await useTheme(page, 'dark')
  await grid.evaluate((el) => {
    el.scrollIntoView({ block: 'center' })
  })
  await captureDesign(page, 'ticket-requirements-mobile')
  for (const [width, height] of [
    [360, 600],
    [320, 570],
    [640, 450],
    [1024, 660],
    [1440, 900],
  ] as const) {
    await page.setViewportSize({ width, height })
    await expect
      .poll(
        () =>
          grid.evaluate((el) => {
            const frame = el.parentElement
            if (!frame) throw new Error('Expected a document table wrapper')
            const cells = Array.from(el.querySelectorAll('th,td'))
            return {
              viewport: document.documentElement.scrollWidth <= innerWidth,
              frame: frame.scrollWidth <= frame.clientWidth + 1,
              cells: cells.every((cell) => cell.scrollWidth <= cell.clientWidth + 1),
            }
          }),
        { message: 'table at ' + String(width) + 'px' },
      )
      .toStrictEqual({ viewport: true, frame: true, cells: true })
  }
  await useTheme(page, 'light')
  await captureDesign(page, 'ticket-requirements')
  await page.setViewportSize({ width: 320, height: 570 })
  await grid.evaluate((el) => {
    el.scrollIntoView({ block: 'center' })
  })
  const heading = grid.getByRole('columnheader', { name: 'Requirement', exact: true })
  expect(
    await heading.evaluate((el) => {
      const range = el.ownerDocument.createRange()
      range.selectNodeContents(el)
      return range.getClientRects().length
    }),
  ).toBe(1)
  await captureDesign(page, 'ticket-requirements-narrow')
})

test('a wide comparison stays scrollable within the document and retains its last column', async ({
  api,
  page,
}) => {
  const source = await api.api('GET', API)
  expect(source.status).toBe(200)
  const cells = Array.from({ length: 9 }, (_, i) => '<td>Region ' + String(i + 1) + '</td>').join(
    '',
  )
  const documents = [
    { stage: 'requirements', html: '<table><tbody><tr>' + cells + '</tr></tbody></table>' },
  ]
  await page.route('**' + API, (route) =>
    route.fulfill({ json: { ...(source.json as object), documents } }),
  )
  await page.setViewportSize({ width: 360, height: 600 })
  await page.goto(api.url + TICKET)
  const table = page.getByRole('region', { name: 'Documents', exact: true }).getByRole('table')
  const last = table.getByRole('cell', { name: 'Region 9' })
  await expect(last).toHaveCount(1)
  await expect(last).not.toBeInViewport()
  await last.scrollIntoViewIfNeeded()
  await expect(last).toBeInViewport()
  expect(
    await table.evaluate((el) => {
      const frame = el.parentElement
      return (
        !!frame &&
        frame.scrollLeft > 0 &&
        frame.scrollWidth > frame.clientWidth &&
        document.documentElement.scrollWidth <= innerWidth
      )
    }),
  ).toBe(true)
})
