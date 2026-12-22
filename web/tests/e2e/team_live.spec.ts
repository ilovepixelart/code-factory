import { execFileSync } from 'node:child_process'
import { appendFileSync, mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { Page, WebSocket } from '@playwright/test'
import {
  type Served,
  card,
  codeFactory,
  expect,
  liveProbe,
  improvementFixture,
  seedInbox,
  start,
  test,
} from './fixtures'
import { present } from '../support/present'
import { OWNER_TOKEN } from './owner'

function inboxName(count: number): string {
  return count > 0 ? `Inbox, ${String(count)} waiting` : 'Inbox'
}

// Deliver the real ready frame after the initial ticket load so its refresh has a
// distinct response. Both tabs finish that refresh before mutation reads are counted.
async function openLiveTicket(
  page: Page,
  url: string,
  observe?: { group: string; received: () => void },
): Promise<void> {
  const loaded = Promise.withResolvers<true>()
  await page.routeWebSocket('**/api/live', (route) => {
    const server = route.connectToServer()
    server.onMessage(async (message) => {
      if (JSON.parse(String(message)).type === 'ready') await loaded.promise
      if (observe && JSON.parse(String(message)).group === observe.group) observe.received()
      route.send(message)
    })
  })
  await page.goto(url)
  await expect(page.getByRole('textbox', { name: 'Title', exact: true })).toBeVisible()
  const refresh = page.waitForResponse(
    (r) => r.url() === url.replace('/tickets/', '/api/tickets/') && r.ok(),
  )
  loaded.resolve(true)
  await refresh
}

for (const remote of [false, true]) {
  test(`a committed answer reaches another tab across ${remote ? 'two processes' : 'one process'}`, async ({
    page: alice,
    browser,
    served,
  }) => {
    // eslint-disable-next-line playwright/no-conditional-in-test -- exercise both server topologies
    const peer = remote ? await start(served.schema) : undefined
    const bobContext = await browser.newContext({
      storageState: await alice.context().storageState(),
    })
    const bob = await bobContext.newPage()
    const detail = await bobContext.newPage()
    const cara = await browser.newPage({ storageState: await alice.context().storageState() })
    try {
      seedInbox(served, {
        ticket: 'CF-1',
        question: { text: 'Which colour?', choices: [{ text: 'Blue' }, { text: 'Red' }] },
      })
      const connected = bob.waitForEvent('websocket', (socket) =>
        socket.url().endsWith('/api/live'),
      )
      await Promise.all([
        alice.goto(served.url + '/inbox'),
        openLiveTicket(detail, (peer?.url ?? served.url) + '/tickets/sample/CF-1'),
        openLiveTicket(cara, served.url + '/tickets/sample/CF-2'),
        bob.goto((peer?.url ?? served.url) + '/inbox'),
      ])
      const socket = await connected
      const questions = bob.getByRole('region', { name: 'Questions' })
      await expect(questions).toContainText('Which colour?')
      const draft = cara.getByRole('textbox', { name: 'Title', exact: true })
      await draft.fill('Unfinished draft')
      const badge = bob.getByRole('link', { name: /^Inbox/ })
      const startingCount = (await served.api('GET', '/api/inbox/count')).json as { count: number }
      const expectedBadge = inboxName(startingCount.count - 1)
      let detailReads = 0
      detail.on('request', (request) => {
        if (new URL(request.url()).pathname === '/api/tickets/sample/CF-1') detailReads++
      })
      let unrelatedReads = 0
      cara.on('request', (request) => {
        if (new URL(request.url()).pathname === '/api/tickets/sample/CF-2') unrelatedReads++
      })
      const boardChanged = cara.waitForResponse(
        (response) =>
          new URL(response.url()).pathname === '/api/board' && response.status() === 200,
      )
      await alice.getByRole('radio', { name: 'Blue' }).check()
      const delivered = socket.waitForEvent(
        'framereceived',
        (frame) => JSON.parse(String(frame.payload)).type === 'question',
      )
      await alice.getByRole('button', { name: 'Answer', exact: true }).click()
      const frame = await delivered
      expect(JSON.parse(String(frame.payload))).toStrictEqual({
        type: 'question',
        ticket: 'CF-1',
        repository: 'sample',
      })
      await expect(questions).toBeHidden()
      await expect(detail.getByRole('button', { name: 'Change answer', exact: true })).toBeVisible()
      await expect(detail.getByRole('paragraph').filter({ hasText: 'Blue' })).toContainText('Blue')
      await expect(badge).toHaveAccessibleName(expectedBadge)
      await boardChanged
      expect(unrelatedReads).toBe(0)
      expect(detailReads).toBe(1)
      await expect(draft).toBeFocused()
      await expect(draft).toHaveValue('Unfinished draft')
      const boardRead = bob.waitForResponse(
        (response) => new URL(response.url()).pathname === '/api/board' && response.ok(),
      )
      await bob.getByRole('link', { name: 'Tickets', exact: true }).click()
      await boardRead
      const answeredCard = card(bob, 'CF-1')
      await expect(answeredCard).toBeVisible()
      await expect(answeredCard).not.toContainText('open question')
    } finally {
      await cara.close()
      await bobContext.close()
      await peer?.stop()
    }
  })
}

// This measurement counts requests both before and after processing a socket event.
function waitForHttpIdle(page: Page): Promise<void> {
  // eslint-disable-next-line playwright/no-networkidle -- establish a quiescent HTTP baseline
  return page.waitForLoadState('networkidle')
}

for (const action of ['check', 'run', 'stage', 'rename'] as const) {
  test(`a remote ticket ${action} refreshes its detail and preserves an unrelated draft`, async ({
    page,
    served,
    browser,
  }) => {
    const other = await browser.newPage({ storageState: await page.context().storageState() })
    const changed = Promise.withResolvers<true>()
    const reads: string[] = []
    const groups = { check: 'checks', run: 'work', stage: 'work', rename: 'tickets' }
    try {
      await Promise.all([
        openLiveTicket(page, served.url + '/tickets/sample/CF-1'),
        openLiveTicket(other, served.url + '/tickets/sample/CF-5', {
          group: groups[action],
          received: () => {
            changed.resolve(true)
          },
        }),
      ])
      const draft = other.getByRole('textbox', { name: 'Title', exact: true })
      await draft.fill('Local check draft')
      await Promise.all([waitForHttpIdle(page), waitForHttpIdle(other)])
      void changed.promise.then(() => {
        other.on('request', (request) => reads.push(new URL(request.url()).pathname))
      })
      const own = page.waitForResponse(
        (r) => r.url().endsWith('/api/tickets/sample/CF-1') && r.ok(),
      )
      const board = other.waitForResponse((r) => r.url().endsWith('/api/board'))
      liveProbe(served, action, '')
      await Promise.all([changed.promise, own, board])
      await waitForHttpIdle(other)
      await expect(draft).toBeFocused()
      await expect(draft).toHaveValue('Local check draft')
      expect(reads).not.toContain('/api/tickets/sample/CF-5')
      const titles = {
        check: 'Specs written',
        run: 'Specs written',
        stage: 'Specs written',
        rename: 'Renamed live ticket',
      }
      const title = titles[action]
      await other.getByRole('button', { name: 'Link a ticket' }).click()
      await other.getByRole('combobox', { name: 'Find a ticket by id or title' }).fill(title)
      await expect(other.getByRole('option').filter({ hasText: title })).toBeVisible()
    } finally {
      await other.close()
    }
  })
}

test('Archive keeps its active search and sort across a remote archive and restore', async ({
  page,
  served,
}) => {
  const peer = await start(served.schema)
  try {
    const ready = page
      .waitForEvent('websocket')
      .then((socket) =>
        socket.waitForEvent(
          'framereceived',
          (frame) => JSON.parse(String(frame.payload)).type === 'ready',
        ),
      )
    const address = peer.url + '/archive?q=Elsewhere&sort=id&dir=desc'
    await page.goto(address)
    await ready
    const search = page.getByPlaceholder('Search by ID or title', { exact: true })
    await expect(search).toHaveValue('Elsewhere')
    const row = page.getByRole('row').filter({ hasText: 'Elsewhere' })
    await expect(row).toHaveCount(0)
    const endpoint = '/api/tickets/second/CF-6'
    expect((await served.api('PATCH', endpoint, { archived: 'true' })).status).toBe(200)
    await expect(row).toBeVisible()
    expect((await served.api('PATCH', endpoint, { archived: '' })).status).toBe(200)
    await expect(row).toHaveCount(0)
    await expect(search).toHaveValue('Elsewhere')
    await expect(page).toHaveURL(address)
  } finally {
    await peer.stop()
  }
})

test('publishing release notes updates an open Released archive', async ({
  page,
  served,
}, info) => {
  const repo = info.outputPath('second')
  mkdirSync(repo, { recursive: true })
  execFileSync('git', ['init', '--quiet', repo])
  const env = {
    ...process.env,
    CODE_FACTORY_DB_SCHEMA: served.schema,
    CODE_FACTORY_STATE_DIR: info.outputPath('state'),
  }
  codeFactory(['track', repo], env)
  const release = (action: string, ...extra: string[]) =>
    codeFactory(['release', action, '1.2.3', '--repository', repo, ...extra], env)
  release('draft')
  const notes = info.outputPath('release.md')
  writeFileSync(notes, 'Ship CF-6.')
  release('edit', '--file', notes)
  const ready = page
    .waitForEvent('websocket')
    .then((socket) =>
      socket.waitForEvent(
        'framereceived',
        (frame) => JSON.parse(String(frame.payload)).type === 'ready',
      ),
    )
  await page.goto(served.url + '/archive?show=released&q=Elsewhere')
  await ready
  await expect(page.getByText('No archived ticket matches “Elsewhere”')).toBeVisible()
  release('publish')
  await expect(page.getByRole('row').filter({ hasText: 'Elsewhere' })).toContainText('1.2.3')
})

test('a database listener reconnect refreshes the visible Inbox', async ({ page, served }) => {
  // Freeze normal polling so only a new ready frame can initiate the recovery snapshot.
  await page.clock.install()
  await page.clock.pauseAt(new Date(Date.now() + 1000))
  const connected = page.waitForEvent('websocket').then(async (socket) => {
    await socket.waitForEvent(
      'framereceived',
      (frame) => JSON.parse(String(frame.payload)).type === 'ready',
    )
    return socket
  })
  await page.goto(served.url + '/inbox')
  const socket = await connected
  await expect(page.getByRole('link', { name: /^Inbox/ })).toBeVisible()
  const lost = socket.waitForEvent(
    'framereceived',
    (frame) => JSON.parse(String(frame.payload)).type === 'unavailable',
  )
  const ready = socket.waitForEvent(
    'framereceived',
    (frame) => JSON.parse(String(frame.payload)).type === 'ready',
  )
  const snapshot = page.waitForResponse(
    (response) => response.url().endsWith('/api/inbox') && response.ok(),
  )
  liveProbe(served, 'interrupt', OWNER_TOKEN)
  await lost
  await ready
  expect((await snapshot).status()).toBe(200)
  await expect(page.getByRole('region', { name: 'Questions' })).toContainText(
    'Missed while the listener was down?',
  )
})

test('only a live owner session from this origin receives team events', async ({
  page,
  served,
}) => {
  const connected = page.waitForEvent('websocket')
  await page.goto(served.url + '/inbox')
  await connected
  expect(() => {
    liveProbe(served, 'expire', OWNER_TOKEN)
  }).not.toThrow()
  await expect(page.getByRole('heading', { name: 'This browser is not signed in' })).toBeVisible()
})

test('a disconnected tab reads missed changes when its socket reconnects', async ({
  page,
  served,
}) => {
  let drop: (() => Promise<void>) | undefined
  let resume: (() => void) | undefined
  const gate = new Promise<void>((resolve) => {
    resume = resolve
  })
  await page.routeWebSocket('**/api/live', async (route) => {
    if (drop) await gate
    const upstream = route.connectToServer()
    drop = async () => {
      await Promise.all([upstream.close(), route.close()])
    }
  })
  await page.goto(served.url + '/inbox')
  const questions = page.getByRole('region', { name: 'Questions' })
  await expect.poll(() => typeof drop).toBe('function')
  await drop?.()
  seedInbox(served, { ticket: 'CF-1', question: { text: 'Posted while disconnected?' } })
  const snapshot = page.waitForResponse(
    (response) => response.url().endsWith('/api/inbox') && response.ok(),
  )
  const started = performance.now()
  resume?.()
  await snapshot
  await expect(questions).toContainText('Posted while disconnected?')
  console.log(JSON.stringify({ recoveryMs: performance.now() - started }))
})

test('comments and messages reach an idle ticket on another server', async ({ page, served }) => {
  const peer = await start(served.schema)
  try {
    const connected = page.waitForEvent('websocket', (socket) => socket.url().endsWith('/api/live'))
    await page.goto(peer.url + '/tickets/sample/CF-1')
    const stream = await connected
    const editor = page.getByRole('textbox', { name: 'New comment' })
    await editor.fill('My unfinished comment')
    for (const [route, text] of [
      ['comments', 'Peer comment for the activity feed'],
      ['messages', 'Peer message for the next run'],
    ] as const) {
      const delivered = stream.waitForEvent(
        'framereceived',
        (frame) => JSON.parse(String(frame.payload)).type === 'post',
      )
      const reply = await served.api('POST', `/api/tickets/sample/CF-1/${route}`, { text })
      expect(reply.status).toBe(200)
      expect(JSON.parse(String((await delivered).payload))).toStrictEqual({
        type: 'post',
        repository: 'sample',
        ticket: 'CF-1',
      })
      await expect(
        page.getByRole('list', { name: 'Activity' }).getByText(text, { exact: true }),
      ).toBeVisible()
    }
    await expect(editor).toHaveValue('My unfinished comment')
    await expect(editor).toBeFocused()
  } finally {
    await peer.stop()
  }
})

async function verifyOutageDraft(page: Page, served: Served) {
  const editor = page.getByRole('textbox', { name: 'New comment' })
  await editor.fill('Draft during outage')
  const text = 'Committed while notifications are unavailable'
  expect((await served.api('POST', '/api/tickets/sample/CF-1/comments', { text })).status).toBe(200)
  await page.clock.install()
  await page.clock.fastForward(10_000)
  await expect(
    page.getByRole('list', { name: 'Activity' }).getByText(text, { exact: true }),
  ).toBeHidden()
  await expect(editor).toHaveValue('Draft during outage')
  return editor
}

test.describe('Replacement for legacy socket outage polling', () => {
  test.describe('an idle ticket polls through a sustained socket outage', () => {
    test('an idle ticket preserves its draft through a sustained socket outage', async ({
      page,
      served,
    }) => {
      await page.routeWebSocket('**/api/live', (route) => route.close())
      await page.goto(served.url + '/tickets/sample/CF-1')
      const editor = await verifyOutageDraft(page, served)
      await expect(editor).toBeFocused()
    })
  })
})

test.describe('Replacement for legacy database listener outage polling', () => {
  test.describe('an idle ticket polls through a sustained PostgreSQL listener outage', () => {
    test('an idle ticket preserves its draft through a sustained PostgreSQL listener outage', async ({
      page,
      served,
    }) => {
      const peer = await start(served.schema, { holdLiveReconnect: true })
      try {
        const connected = page.waitForEvent('websocket').then(async (socket) => {
          await socket.waitForEvent(
            'framereceived',
            (frame) => JSON.parse(String(frame.payload)).type === 'ready',
          )
          return socket
        })
        await page.goto(peer.url + '/tickets/sample/CF-1')
        const socket = await connected
        const down = socket.waitForEvent(
          'framereceived',
          (frame) => JSON.parse(String(frame.payload)).type === 'unavailable',
        )
        liveProbe(served, 'disconnect', OWNER_TOKEN)
        await down
        const editor = await verifyOutageDraft(page, served)
        await expect(editor).toBeFocused()
        expect(socket.isClosed()).toBe(false)
      } finally {
        await peer.stop()
      }
    })
  })
})

test('expanded session history stays in place when another process appends a prompt', async ({
  page,
  served,
}, info) => {
  const id = 'long-live-session'
  const state = info.outputPath('state')
  const spool = join(state, 'spool')
  mkdirSync(spool, { recursive: true })
  const start = Date.now() / 1000 - 1200
  function ingest(first: number, count: number) {
    const lines = Array.from({ length: count }, (_, index) =>
      JSON.stringify({
        session_id: id,
        hook_event_name: 'UserPromptSubmit',
        transcript_path: join(state, 'transcript.jsonl'),
        prompt: `History prompt ${String(first + index)}`,
        _captured_at: start + first + index,
      }),
    )
    appendFileSync(join(spool, id + '.jsonl'), lines.join('\n') + '\n')
    codeFactory(['sessions', 'ingest'], {
      ...process.env,
      CODE_FACTORY_DB_SCHEMA: served.schema,
      CODE_FACTORY_STATE_DIR: state,
    })
  }
  ingest(1, 1020)
  await page.goto(served.url + '/sessions/' + id)
  await page.getByRole('button', { name: 'Show earlier' }).click()
  const timeline = page.getByRole('list', { name: 'Timeline', exact: true })
  const oldest = timeline.getByRole('button', { name: /Turn 21 History prompt 21\b/ })
  await expect(oldest).toBeAttached()
  const anchor = timeline.getByRole('button', { name: /Turn 26 History prompt 26\b/ })
  await anchor.evaluate((el) => {
    el.scrollIntoView({ block: 'center', behavior: 'instant' })
  })
  const top = () => anchor.evaluate((el) => el.getBoundingClientRect().top)
  const before = await top()
  ingest(1021, 1)
  await expect(timeline.getByRole('button', { name: /History prompt 1021\b/ })).toBeAttached()
  await expect(oldest).toBeAttached()
  expect(Math.abs((await top()) - before)).toBeLessThanOrEqual(1)
})

test('a session committed by another process appears in the open timeline without a poll', async ({
  page,
  served,
}, info) => {
  const id = 'live-timeline'
  let connections = 0
  page.on('websocket', () => connections++)
  await page.clock.install()
  const startAt = Date.now() + 1000
  await page.clock.pauseAt(new Date(startAt))
  const ready = page.waitForEvent('websocket').then(async (socket) => {
    await socket.waitForEvent(
      'framereceived',
      (frame) => JSON.parse(String(frame.payload)).type === 'ready',
    )
    return socket
  })
  await page.goto(served.url + '/sessions/' + id)
  const socket = await ready
  await expect(page.getByText('No session ' + id)).toBeVisible()
  const state = info.outputPath('state')
  const spool = join(state, 'spool')
  mkdirSync(spool, { recursive: true })
  const event = {
    session_id: id,
    hook_event_name: 'UserPromptSubmit',
    transcript_path: join(state, 'transcript.jsonl'),
    prompt: 'From the other process',
    _captured_at: Date.now() / 1000,
  }
  writeFileSync(join(spool, id + '.jsonl'), JSON.stringify(event) + '\n')
  const frame = socket.waitForEvent('framereceived', (frame) => {
    const event = JSON.parse(String(frame.payload)) as { type: string; session?: string }
    return event.type === 'session' && event.session === id
  })
  codeFactory(['sessions', 'ingest'], {
    ...process.env,
    CODE_FACTORY_DB_SCHEMA: served.schema,
    CODE_FACTORY_STATE_DIR: state,
  })
  expect(JSON.parse(String((await frame).payload))).toStrictEqual({ type: 'session', session: id })
  await expect(page.getByRole('main')).toContainText('From the other process')
  let reads = 0
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.endsWith('/timeline')) reads++
  })
  await page.clock.fastForward(7000)
  const facts = page.getByRole('region', { name: 'Session', exact: true })
  // Only the transcript changes; no ingest or page timer can deliver its new usage.
  writeFileSync(
    event.transcript_path,
    JSON.stringify({
      type: 'assistant',
      message: { id: 'live-usage-1', usage: { input_tokens: 123 } },
    }) + '\n',
  )
  await expect(facts).toContainText('123 in')
  // Age the session without firing the live socket watchdog. A reconnect refetches the timeline.
  await page.clock.setSystemTime(new Date(startAt + 601_000))
  await page.clock.runFor(1000)
  await expect(facts).toContainText('Stale')
  await page.clock.setSystemTime(new Date(startAt + 3_601_000))
  await page.clock.runFor(1000)
  await expect(facts).toContainText('Ended')
  expect(socket.isClosed()).toBe(false)
  expect(connections).toBe(1)
  expect(reads).toBe(0)
})

test.describe('Replacement for legacy timeline outage polling', () => {
  test.describe('a disconnected Sessions timeline keeps reading over HTTP', () => {
    test('a disconnected Sessions timeline has no periodic HTTP reads', async ({
      page,
      served,
    }) => {
      await page.routeWebSocket('**/api/live', (socket) => socket.close())
      await page.goto(served.url + '/sessions/missing-test-session')
      await expect(page.getByText('No session missing-test-session')).toBeVisible()
      let reads = 0
      page.on('request', (request) => {
        if (new URL(request.url()).pathname.endsWith('/timeline')) reads++
      })
      await page.clock.install()
      await page.clock.fastForward(10_000)
      expect(reads).toBe(0)
    })
  })
})

test('a remote memory proposal refreshes Memory while an entry is being drafted', async ({
  page,
  served,
}) => {
  const ready = page
    .waitForEvent('websocket')
    .then((socket) =>
      socket.waitForEvent(
        'framereceived',
        (frame) => JSON.parse(String(frame.payload)).type === 'ready',
      ),
    )
  await page.goto(served.url + '/memory?q=measure')
  await ready
  await page.getByRole('button', { name: 'Add an entry' }).click()
  const draft = page.getByRole('textbox', { name: 'Statement' })
  await draft.fill('Unfinished local entry')
  const statement = 'Measure before tuning'
  seedInbox(served, {
    ticket: 'CF-2',
    memoryProposal: { statement, why: 'Check the baseline', scope: '' },
  })
  // The open editor hides the list from screen readers. Check the live update behind it first.
  await expect(page.getByText(statement, { exact: true })).not.toHaveCount(0)
  await expect(draft).toHaveValue('Unfinished local entry')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('article', { name: statement, exact: true })).toBeVisible()
  await expect(page).toHaveURL(served.url + '/memory?q=measure')
})

test('a remote Memory proposal refreshes the aggregate and its repository only', async ({
  page,
  served,
  context,
}) => {
  const sample = await context.newPage()
  const second = await context.newPage()
  await Promise.all([
    page.goto(served.url + '/memory?q=measure'),
    sample.goto(served.url + '/memory?repository=sample'),
    second.goto(served.url + '/memory?repository=second'),
  ])
  await Promise.all([page, sample, second].map(waitForHttpIdle))
  await sample.getByRole('button', { name: 'Add an entry' }).click()
  const draft = sample.getByRole('textbox', { name: 'Statement' })
  await draft.fill('Unfinished local entry')
  const reads: string[] = []
  second.on('request', (request) => reads.push(new URL(request.url()).pathname))
  const statement = 'Measure before tuning'
  seedInbox(served, {
    ticket: 'CF-2',
    memoryProposal: { statement, why: 'Check the baseline', scope: '' },
  })
  await expect(page.getByRole('article', { name: statement, exact: true })).toBeVisible()
  // The open editor hides the list from screen readers. Check the live update behind it first.
  await expect(sample.getByText(statement, { exact: true })).not.toHaveCount(0)
  await waitForHttpIdle(second)
  expect(reads).not.toContain('/api/memory')
  await expect(draft).toHaveValue('Unfinished local entry')
  await sample.keyboard.press('Escape')
  await expect(sample.getByRole('article', { name: statement, exact: true })).toBeVisible()
  await expect(sample).toHaveURL(served.url + '/memory?repository=sample')
})

test('tracking a repository updates the open Factory scorers range', async ({
  page,
  served,
}, info) => {
  const repo = info.outputPath('scored')
  const config = join(repo, '.code-factory')
  mkdirSync(config, { recursive: true })
  execFileSync('git', ['init', '--quiet', repo])
  writeFileSync(
    join(config, 'config.toml'),
    '[[scorers]]\nname = "tidy"\nquestion = "Did it stay small?"\n',
  )
  const address = served.url + '/analytics/scorers?range=30d'
  const ready = page
    .waitForEvent('websocket')
    .then((socket) =>
      socket.waitForEvent(
        'framereceived',
        (frame) => JSON.parse(String(frame.payload)).type === 'ready',
      ),
    )
  await page.goto(address)
  await ready
  await expect(page.getByText('No scorers defined')).toBeVisible()
  codeFactory(['track', repo], {
    ...process.env,
    CODE_FACTORY_DB_SCHEMA: served.schema,
    CODE_FACTORY_STATE_DIR: info.outputPath('state'),
  })
  await expect(page.getByText('Did it stay small?', { exact: true })).toBeVisible()
  writeFileSync(
    join(config, 'config.toml'),
    '[[scorers]]\nname = "tidy"\nquestion = "Did the tests pass?"\n',
  )
  await expect(page.getByText('Did the tests pass?', { exact: true })).toBeVisible()
  await expect(page).toHaveURL(address)
})

test('the team socket follows client-side navigation and stays closed on static pages', async ({
  page,
  served,
}) => {
  const sockets: WebSocket[] = []
  page.on('websocket', (socket) => {
    if (new URL(socket.url()).pathname === '/api/live') sockets.push(socket)
  })

  await page.goto(served.url + '/design')
  await expect(page.getByRole('heading', { name: 'Theme', exact: true })).toBeVisible()
  await page.goto(served.url + '/missing-live-route')
  const missing = page.getByRole('heading', { name: 'Nothing at this address' })
  await expect(missing).toBeVisible()
  expect(sockets).toHaveLength(0)

  const teamReady = () =>
    page
      .waitForEvent('websocket', (socket) => socket.url().endsWith('/api/live'))
      .then(async (socket) => {
        await socket.waitForEvent(
          'framereceived',
          (frame) => JSON.parse(String(frame.payload)).type === 'ready',
        )
        return socket
      })
  const opened = teamReady()
  await page.getByRole('main').getByRole('link', { name: 'Tickets' }).click()
  const first = await opened
  const closed = first.waitForEvent('close')
  await page.goBack()
  await expect(missing).toBeVisible()
  await closed
  expect(sockets).toHaveLength(1)

  const reopened = teamReady()
  await page.goForward()
  await reopened
  await expect(page).toHaveURL(served.url + '/tickets')
  expect(sockets).toHaveLength(2)
})

test('a live board update preserves the column scroll position and active filter', async ({
  page,
  served,
}) => {
  await page.setViewportSize({ width: 1200, height: 600 })
  const ids: string[] = []
  for (let i = 0; i < 10; i++) {
    const created = await served.api('POST', '/api/tickets', {
      repository: 'sample',
      type: 'bug',
      title: `Scroll fixture ${String(i)}`,
    })
    expect(created.status).toBe(201)
    ids.push((created.json as { id: string }).id)
  }
  const address = served.url + '/tickets?type=bug'
  await page.goto(address)
  const target = page.getByText('Scroll fixture 0', { exact: true })
  await expect(target).toBeAttached()
  const offset = () =>
    target.evaluate((el) => el.closest('[data-slot="scroll-area-viewport"]')?.scrollTop)
  await target.evaluate((el) =>
    el.closest('[data-slot="scroll-area-viewport"]')?.scrollTo({ top: 200, behavior: 'instant' }),
  )
  const before = await offset()
  expect(before).toBeGreaterThan(0)
  const changed = await served.api(
    'PATCH',
    '/api/tickets/sample/' + present(ids[1], 'created ticket'),
    {
      title: 'Remote board edit',
    },
  )
  expect(changed.status).toBe(200)
  await expect(page.getByText('Remote board edit', { exact: true })).toBeAttached()
  await expect(page.getByLabel('Active filters').getByText('type: bug')).toBeVisible()
  await expect(page).toHaveURL(address)
  expect(await offset()).toBe(before)
})

test('benchmark receipts refresh on commit and reconnect, and rollback stays silent', async ({
  page,
  served,
}, info) => {
  const path = info.outputPath('benchmark.json')
  const repository = info.outputPath('benchmark-project')
  mkdirSync(repository, { recursive: true })
  execFileSync('git', ['init', '--quiet', repository])
  const env = {
    ...process.env,
    CODE_FACTORY_DB_SCHEMA: served.schema,
    CODE_FACTORY_STATE_DIR: info.outputPath('state'),
  }
  codeFactory(['track', repository], env)
  const record = (model: string) => {
    writeFileSync(
      path,
      JSON.stringify({
        receipt: model,
        recorded_at: new Date().toISOString(),
        kind: 'build',
        setup: { stage: 'build', model },
        runs: 1,
        pass_at_1: 1,
        pass_k: 1,
        pass_at_k: 1,
        benchmark: {
          status: 'completed',
          runner: 'ci',
          revision: 'sha256:' + 'a'.repeat(64),
          k: 1,
        },
      }),
    )
    codeFactory(
      ['eval', 'record', 'smoke', '--repository', 'benchmark-project', '--input', path],
      env,
    )
  }
  const ready = Promise.withResolvers<true>()
  const marker = Promise.withResolvers<true>()
  const reconnect = Promise.withResolvers<true>()
  let drop: (() => Promise<void>) | undefined
  let events = 0
  await page.routeWebSocket('**/api/live', async (route) => {
    if (drop) await reconnect.promise
    const upstream = route.connectToServer()
    upstream.onMessage((message) => {
      const event = JSON.parse(String(message))
      if (event.type === 'ready') ready.resolve(true)
      if (event.group === 'benchmarks') events++
      if (event.group === 'archive') marker.resolve(true)
      route.send(message)
    })
    drop = async () => {
      await Promise.all([upstream.close(), route.close()])
    }
  })
  await page.goto(served.url + '/analytics/benchmarks')
  await ready.promise
  await expect(page.getByText('No completed benchmarks in this range.')).toBeVisible()
  record('first')
  await expect(page.getByRole('cell', { name: 'first', exact: true })).toBeVisible()
  liveProbe(served, 'benchmark-rollback', '')
  await marker.promise
  expect(events).toBe(1)
  await drop?.()
  record('missed')
  await expect(page.getByRole('cell', { name: 'missed', exact: true })).toHaveCount(0)
  reconnect.resolve(true)
  await expect(page.getByRole('cell', { name: 'missed', exact: true })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'first', exact: true })).toBeVisible()
})

test('linked improvement PRs page past twenty and follow remote merges', async ({
  page,
  served,
}) => {
  const failure = improvementFixture(served, 'seed')
  const unrelatedDone = Promise.withResolvers<true>()
  const ready = Promise.withResolvers<true>()
  const loaded = Promise.withResolvers<true>()
  await page.routeWebSocket('**/api/live', (route) => {
    const server = route.connectToServer()
    server.onMessage(async (message) => {
      if (JSON.parse(String(message)).type === 'ready') {
        await loaded.promise
        ready.resolve(true)
      }
      if (JSON.parse(String(message)).group === 'archive') unrelatedDone.resolve(true)
      route.send(message)
    })
  })
  await page.goto(served.url + '/analytics/self-improvement?range=30d')
  await expect(page.getByRole('link', { name: '#20', exact: true })).toBeVisible()
  const refreshed = page.waitForResponse(
    (response) => new URL(response.url()).pathname === '/api/evals/improvements' && response.ok(),
  )
  loaded.resolve(true)
  await ready.promise
  await refreshed
  await waitForHttpIdle(page)
  const reads: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/api/evals/improvements') reads.push(request.url())
  })
  improvementFixture(served, '22')
  await unrelatedDone.promise
  await waitForHttpIdle(page)
  expect(reads).toHaveLength(0)
  const result = await served.api('PUT', '/api/evals/improvement-links', {
    repository: 'sample',
    failure_id: failure,
    pull_url: 'https://github.com/sample/browser/pull/21',
  })
  expect(result.status).toBe(204)
  const row = page
    .getByRole('listitem')
    .filter({ has: page.getByRole('link', { name: '#21', exact: true }) })
  await expect(row).toContainText('Open')
  expect(reads.length).toBeGreaterThan(0)
  await page.getByRole('button', { name: 'Load more pull requests' }).click()
  await expect(page.getByRole('link', { name: '#1', exact: true })).toBeVisible()
  improvementFixture(served, '21')
  await expect(row).toContainText('Merged')
  await expect(page.getByRole('link', { name: '#1', exact: true })).toBeVisible()
  await page
    .getByRole('navigation', { name: 'Analytics pages' })
    .getByRole('tab', { name: 'Flow', exact: true })
    .click()
  await expect(page).toHaveURL(served.url + '/analytics?range=30d')
})
