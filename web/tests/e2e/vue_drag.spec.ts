// CF-222 acceptance flows: dragging cards on the Vue board, served by the server over the
// board sample.

import type { Locator, Page } from '@playwright/test'
import { TIMEOUT, card, cards, expect, present, settle, test, toasts } from './fixtures'
import { STAGE_LABELS } from '../../src/lib/board'

const COLUMN = new RegExp(`^(${Object.values(STAGE_LABELS).join('|')})$`)

function column(page: Page, label: string): Locator {
  return page.getByRole('region', { name: label, exact: true })
}

/** A column's card list. */
function cardsOf(page: Page, label: string): Locator {
  return column(page, label).getByRole('list', { name: `${label} tickets`, exact: true })
}

/** Take hold of a card by its body, away from its menu and links; where the pointer holds it. */
async function press(page: Page, item: Locator): Promise<{ x: number; y: number }> {
  const box = await item.boundingBox()
  expect(box).not.toBeNull()
  const { x, y, height } = present(box, 'the card')
  const at = { x: x + 20, y: y + height - 12 }
  await page.mouse.move(at.x, at.y)
  await page.mouse.down()
  // CF-840-R3: a card lifts once its press is held 250 ms, when Sortable marks it chosen.
  await expect(item).toHaveClass(/sortable-chosen/)
  return at
}

/** Drag a card with the pointer onto `target`, over its middle or just below it. The target is
 *  measured once the drag has begun, since folded columns open then and the others narrow. */
async function drag(
  page: Page,
  item: Locator,
  target: Locator,
  below = false,
  expectedStage?: string,
): Promise<void> {
  const at = await press(page, item)
  await page.mouse.move(at.x, at.y + 10, { steps: 5 })
  const folded = page.getByRole('main').getByRole('button', { name: COLUMN, expanded: false })
  await expect(folded).toHaveCount(0)
  await settle(page)
  await target.scrollIntoViewIfNeeded()
  const box = await target.boundingBox()
  expect(box).not.toBeNull()
  const drawn = present(box, 'the target')
  const y = drawn.y + (below ? drawn.height * 0.85 : drawn.height / 2)
  await page.mouse.move(drawn.x + drawn.width / 2, y, { steps: 20 })
  const stage = await target.evaluate((node) =>
    node.closest('[data-stage]')?.getAttribute('data-stage'),
  )
  if (stage) {
    await expect
      .poll(() =>
        page.evaluate(() =>
          document
            .querySelector('.sortable-ghost')
            ?.closest('[data-stage]')
            ?.getAttribute('data-stage'),
        ),
      )
      .toBe(expectedStage ?? stage)
  }
  await page.mouse.up()
}

async function order(page: Page, label: string): Promise<string[]> {
  const found: string[] = []
  for (const item of await cards(column(page, label)).all()) {
    found.push(
      `${String(await item.getAttribute('data-repository'))}/${String(await item.getAttribute('data-ticket'))}`,
    )
  }
  return found
}

test('e2e_a_card_dragged_to_another_column_moves', async ({ served, writesBoard }) => {
  await drag(writesBoard, card(writesBoard, 'CF-2'), card(column(writesBoard, 'Spec'), 'CF-1'))
  const notice = toasts(writesBoard)
  await notice.getByText('Moved CF-2 to Spec').waitFor({ timeout: TIMEOUT })
  await expect
    .poll(async () => (await served.api('GET', '/api/tickets/sample/CF-2')).json)
    .toMatchObject({ current_stage: 'spec' })
  const moved = card(column(writesBoard, 'Spec'), 'CF-2')
  await moved.waitFor({ timeout: TIMEOUT })

  await expect(notice.getByRole('button', { name: 'Undo' })).toBeVisible()
  // The moved card can still be taken hold of: the pointer over it shows the grab cursor.
  await expect(moved).toHaveCSS('cursor', 'grab')
})

// CF-840-R2: a click on a card's title that drifts a few pixels opens the ticket, and the card
// stays in its column with no move sent.
test('e2e_a_click_opens_the_ticket_and_leaves_the_card', async ({ writesBoard }) => {
  const moves: string[] = []
  writesBoard.on('request', (r) => {
    if (r.url().endsWith('/move')) moves.push(r.url())
  })
  const title = card(writesBoard, 'CF-2').getByRole('link', { name: 'A bug in flight' })
  const box = present(await title.boundingBox(), 'the title')
  await writesBoard.mouse.move(box.x + 5, box.y + box.height / 2)
  await writesBoard.mouse.down()
  await writesBoard.mouse.move(box.x + 8, box.y + box.height / 2, { steps: 3 })
  await writesBoard.mouse.up()

  // A click on the board opens the ticket in its panel.
  await writesBoard.getByRole('form', { name: 'Edit ticket CF-2' }).waitFor({ timeout: TIMEOUT })
  await writesBoard.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(card(column(writesBoard, 'Build'), 'CF-2')).toHaveCount(1)
  expect(moves).toStrictEqual([])
})

test('e2e_a_refused_drop_puts_the_card_back', async ({ served, writesBoard }) => {
  const before = await served.fields('CF-1')
  await drag(writesBoard, card(writesBoard, 'CF-1'), card(column(writesBoard, 'Build'), 'CF-2'))
  await toasts(writesBoard)
    .getByText(
      'CF-1 needs a branch before Build: start an agent on it, or run code-factory start CF-1',
    )
    .waitFor({ timeout: TIMEOUT })
  await card(column(writesBoard, 'Spec'), 'CF-1').waitFor({ timeout: TIMEOUT })

  await expect(card(column(writesBoard, 'Build'), 'CF-1')).toHaveCount(0)
  expect(await served.fields('CF-1')).toStrictEqual(before)
})

async function reorderAndReload(page: Page, direction: 'up' | 'down'): Promise<string[]> {
  const before = await order(page, 'Spec')
  const up = direction === 'up'
  const moved = present(before.at(up ? -1 : 0), 'the moved card')
  const target = present(before.at(up ? 0 : -1), 'the target card')
  const expected = before.filter((key) => key !== moved)
  if (up) expected.unshift(moved)
  else expected.push(moved)
  const locate = (key: string) => {
    const [repository, id] = key.split('/')
    return card(page, present(id, 'the ticket id'), repository)
  }
  const response = page.waitForResponse((r) => r.url().endsWith('/move'))
  await drag(page, locate(moved), locate(target), !up)
  const answer = await response
  expect(answer.status()).toBe(200)
  expect(answer.request().postDataJSON()).toMatchObject({ stage: 'spec', order: expected })
  await page.reload()
  return expected
}

test('e2e_a_card_dragged_up_its_column_takes_that_place', async ({ writesBoard }) => {
  const expected = await reorderAndReload(writesBoard, 'up')
  await expect.poll(() => order(writesBoard, 'Spec')).toStrictEqual(expected)
})

test('e2e_a_drop_within_a_column_ranks_it', async ({ writesBoard }) => {
  const expected = await reorderAndReload(writesBoard, 'down')
  await expect.poll(() => order(writesBoard, 'Spec')).toStrictEqual(expected)
})

test('e2e_the_board_holds_still_during_a_drag', async ({ served, page }) => {
  const connected = page
    .waitForEvent('websocket', (socket) => socket.url().endsWith('/api/live'))
    .then(async (socket) => {
      await socket.waitForEvent(
        'framereceived',
        (frame) => JSON.parse(String(frame.payload)).type === 'ready',
      )
      return socket
    })
  await page.goto(served.url + '/tickets')
  const socket = await connected
  const source = card(column(page, 'Build'), 'CF-2')
  const at = await press(page, source)
  await page.mouse.move(at.x, at.y + 10, { steps: 5 })
  await expect(source).toHaveClass(/sortable-ghost/)

  const reads: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/api/board') reads.push(request.url())
  })
  const changed = socket.waitForEvent('framereceived', (frame) => {
    const event = JSON.parse(String(frame.payload))
    return event.type === 'views' && event.group === 'tickets'
  })
  const created = await served.api('POST', '/api/tickets', {
    repository: 'sample',
    title: 'Made meanwhile',
  })
  expect(created.status).toBe(201)
  await changed
  const added = page.getByText('Made meanwhile', { exact: true })
  await expect(added).toHaveCount(0)
  expect(reads).toStrictEqual([])
  await page.mouse.up()
  await expect(added).toBeVisible()
})

test('grouped_board_moves_a_ticket_within_its_repository', async ({ served, writesBoard }) => {
  await writesBoard.goto(`${served.url}/tickets?lanes=repository`)
  const lane = column(writesBoard, 'Spec').getByRole('list', { name: 'sample, Spec tickets' })
  const origin = card(column(writesBoard, 'Build'), 'CF-2')
  await origin.waitFor({ timeout: TIMEOUT })
  await drag(writesBoard, origin, card(lane, 'CF-1'))
  await expect(card(lane, 'CF-2')).toBeVisible()
  await expect
    .poll(async () => (await served.api('GET', '/api/tickets/sample/CF-2')).json)
    .toMatchObject({ current_stage: 'spec' })
})

test('e2e_a_lane_takes_only_its_own_cards', async ({ served, writesBoard }) => {
  await writesBoard.goto(`${served.url}/tickets?lanes=repository`)
  const otherLane = column(writesBoard, 'Spec').getByRole('list', {
    name: 'second, Spec tickets',
    exact: true,
  })
  await otherLane.waitFor({ timeout: TIMEOUT })
  const before = await served.fields('CF-2')
  const moves: string[] = []
  writesBoard.on('request', (r) => {
    if (r.url().endsWith('/move')) moves.push(r.url())
  })
  const refreshed = writesBoard.waitForResponse((r) => r.url().endsWith('/api/board'))
  await drag(writesBoard, card(writesBoard, 'CF-2'), otherLane, false, 'build')
  await refreshed
  await expect(card(column(writesBoard, 'Build'), 'CF-2')).toHaveCount(1)
  await expect(card(otherLane, 'CF-2')).toHaveCount(0)
  expect(moves).toStrictEqual([])
  expect(await served.fields('CF-2')).toStrictEqual(before)
})

test('e2e_folded_columns_open_to_take_a_drop', async ({ served, writesBoard }) => {
  const review = column(writesBoard, 'Review')
  await expect(review).toHaveAttribute('data-collapsed', '')
  const before = await served.fields('CF-2')
  await drag(writesBoard, card(writesBoard, 'CF-2'), cardsOf(writesBoard, 'Review'))
  await expect(toasts(writesBoard)).toContainText(/CF-2 needs .* before Review/)
  await expect(review).toHaveAttribute('data-collapsed', '')
  expect(await served.fields('CF-2')).toStrictEqual(before)
})
