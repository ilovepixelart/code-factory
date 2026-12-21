// CF-373 acceptance flows: the Agents page shows each agent as a card in a grid, a working one
// naming its ticket, served by the server without the run follower so the written claim and
// run stay as written. CF-377: each card says what its agent last did. CF-378: each card says
// whether its connection answers, against a fake model server on a free port of 127.0.0.1.
// CF-389: a card says its model is loaded with too little context, and its run is refused.
// CF-401: an agent's model is tested with a tool call and a JSON answer, and a failed test holds
// its runs.
// CF-395: a run that met a usage limit shows on its ticket's card and its agent's card.

import { mkdirSync, writeFileSync } from 'node:fs'
import { createServer, type Server } from 'node:http'
import type { AddressInfo } from 'node:net'
import { test as base } from './tracked_board_fixture'
import { join } from 'node:path'
import type { Locator, Page } from '@playwright/test'
import {
  TIMEOUT,
  box,
  card,
  expect,
  serve,
  toasts,
  Served,
  drawnIn,
  defineAgents,
  seedRuns,
  ticketRuns,
} from './fixtures'

/** A pid no process can hold, so nothing a test writes is ever signalled. */
const NO_PROCESS = 2_147_483_647
const TEAM = ['qwen', 'bonsai', 'gemma', 'granite', 'muse']

/** The board with five agents, `qwen` holding CF-2 by a fresh claim and an active run. */
const test = base.extend<{ team: Served }>({
  team: async ({}, use) => {
    const { served, stop } = await serve('recorded-runs')
    try {
      await defineAgents(
        served,
        TEAM.map((name) => ({ name, runtime: 'claude', roles: ['spec'] })),
      )
      const now = Date.now()
      seedRuns(served, [
        {
          id: 'r-qwen',
          ticket_id: 2,
          ticket_key: 'CF-2',
          repository: 'sample',
          stage: 'spec',
          pid: NO_PROCESS,
          started_at: new Date(now).toISOString(),
          agent: 'qwen',
          claim_heartbeat: now / 1000,
        },
      ])
      await use(served)
    } finally {
      await stop()
    }
  },
})

function agentCards(page: Page): Locator {
  return page.getByRole('region', { name: /^Agents/ }).getByRole('listitem')
}

test('e2e_an_agent_card_links_to_its_ticket', async ({ team, page }) => {
  await page.goto(`${team.url}/agents`)
  const qwen = page.getByRole('listitem', { name: 'qwen' })
  await qwen.waitFor({ timeout: TIMEOUT })

  await expect(qwen.getByText('Working CF-2')).toBeVisible()
  for (const name of TEAM.slice(1)) {
    await expect(
      page.getByRole('listitem', { name }).getByText('Idle', { exact: true }),
    ).toBeVisible()
  }
  await qwen.getByText('Working CF-2').getByRole('link', { name: 'CF-2' }).click()

  await expect(page).toHaveURL(`${team.url}/tickets/sample/CF-2`)
})

test('e2e_agent_cards_fill_the_width', async ({ team, page }) => {
  const across: number[] = []
  for (const [width, height] of [
    [1600, 900],
    [1024, 800],
    [390, 844],
  ] as const) {
    await page.setViewportSize({ width, height })
    await page.goto(`${team.url}/agents`)
    await expect(agentCards(page)).toHaveCount(TEAM.length, { timeout: TIMEOUT })
    const tops = await Promise.all(
      (await agentCards(page).all()).map(async (c) => (await box(c)).y),
    )
    across.push(tops.filter((top) => top === tops[0]).length)
  }

  expect(across).toStrictEqual([2, 2, 1])
})

test('e2e_an_agent_is_paused_from_its_card', async ({ team, page }) => {
  await page.goto(`${team.url}/agents`)
  const gemma = page.getByRole('listitem', { name: 'gemma' })
  await gemma.waitFor({ timeout: TIMEOUT })

  await expect(
    page.getByText(
      'Agents start only by hand: set [agents] slots in repository settings to enable automatic starts.',
    ),
  ).toBeVisible()
  await gemma.getByRole('button', { name: 'Pause gemma' }).click()
  await expect(gemma.getByText(/^Paused \d\d:\d\d$/)).toBeVisible({ timeout: TIMEOUT })
  await page
    .getByRole('listitem', { name: 'qwen' })
    .getByRole('button', { name: 'Pause qwen' })
    .click()
  await expect(page.getByText('Finishing CF-2, then paused')).toBeVisible({ timeout: TIMEOUT })
  // The cards keep their places while the pointer or focus is on them (CF-480-R2): leave them.
  await page.mouse.move(1, 1)
  await page.getByRole('heading', { name: 'Agents', level: 1 }).click()
  const order = () =>
    agentCards(page).evaluateAll((cards) => cards.map((card) => card.getAttribute('aria-label')))
  await expect.poll(order).toStrictEqual(['qwen', 'gemma', 'bonsai', 'granite', 'muse'])
  await gemma.getByRole('button', { name: 'Resume gemma' }).click()

  await expect(gemma.getByText('Idle', { exact: true })).toBeVisible({ timeout: TIMEOUT })
})

// A button disabled while its own request runs drops focus to the page body: Pause keeps it.
test('e2e_pause_keeps_keyboard_focus', async ({ team, page }) => {
  await page.goto(`${team.url}/agents`)
  const gemma = page.getByRole('listitem', { name: 'gemma' })
  await gemma.waitFor({ timeout: TIMEOUT })

  await gemma.getByRole('button', { name: 'Pause gemma' }).focus()
  await page.keyboard.press('Enter')

  await expect(gemma.getByText(/^Paused \d\d:\d\d$/)).toBeVisible({ timeout: TIMEOUT })
  await expect(gemma.getByRole('button', { name: 'Resume gemma' })).toBeFocused()
})

/** A run of `agent` on `ticket` that started `ago` seconds before `now` and has not ended. */
function activeRun(agent: string, ticket: number, ago: number, now: number) {
  return {
    id: `r-${agent}`,
    ticket_id: ticket,
    ticket_key: `CF-${String(ticket)}`,
    repository: 'sample',
    claim_heartbeat: now,
    branch: '',
    worktree: '',
    stage: 'spec',
    pid: NO_PROCESS,
    started_at: now - ago,

    looping: false,
    agent,
  }
}

test('e2e_a_working_agent_shows_its_usage', async ({ page }) => {
  const { served, stop } = await serve('recorded-runs')
  const now = Date.now() / 1000
  const limits = { roles: ['spec'], max_tokens: 2_000_000, max_seconds: 3600 }
  await defineAgents(served, [
    { name: 'qwen', runtime: 'claude', ...limits },
    { name: 'bonsai', runtime: 'claude', ...limits },
    { name: 'gemma', runtime: 'claude', ...limits },
  ])
  seedRuns(served, [
    { ...activeRun('qwen', 2, 720, now), tokens: 1200000 },
    activeRun('bonsai', 3, 3600, now),
  ])
  try {
    await page.goto(`${served.url}/agents`)
    const qwen = page.getByRole('listitem', { name: 'qwen' })
    const bonsai = page.getByRole('listitem', { name: 'bonsai' })
    await qwen.waitFor({ timeout: TIMEOUT })

    const qwenTokens = qwen.getByRole('button', { name: 'qwen tokens' })
    await expect(qwenTokens).toHaveAccessibleName(/1.2 M of 2 M tokens$/)
    await expect(qwen.getByRole('button', { name: 'qwen time' })).toHaveAccessibleName(
      /12 of 60 min$/,
    )
    expect(await drawnIn(qwenTokens, 'destructive')).toBe(false)
    await expect(bonsai.getByText('claude reports tokens when its run ends')).toBeVisible()
    await expect(bonsai.getByRole('button', { name: / (time|tokens),/ })).toHaveCount(1)
    const bonsaiTime = bonsai.getByRole('button', { name: 'bonsai time' })
    await expect(bonsaiTime).toHaveAccessibleName(/60 of 60 min$/)
    expect(await drawnIn(bonsaiTime, 'destructive')).toBe(true)
    await expect(
      page
        .getByRole('listitem', { name: 'gemma' })
        .getByRole('button', { name: / (time|tokens),/ }),
    ).toHaveCount(0)
  } finally {
    await stop()
  }
})

test('e2e_claude_code_agents_are_shown_global_and_local', async ({ tracked, page }) => {
  const served = tracked
  const { repo, claude } = tracked
  mkdirSync(join(claude, 'agents'))
  writeFileSync(
    join(claude, 'agents', 'code-reviewer.md'),
    '---\nname: code-reviewer\ndescription: >-\n  Reviews a diff.\ntools: Read, Grep\n---\n',
  )
  mkdirSync(join(repo, '.claude', 'agents'), { recursive: true })
  writeFileSync(
    join(repo, '.claude', 'agents', 'ticket-worker.md'),
    '---\nname: ticket-worker\ndescription: Takes one ticket.\nmodel: sonnet\n---\n',
  )

  await page.goto(`${served.url}/agents`)
  const section = page.getByRole('region', { name: /^Claude Code agents/ })
  const rows = section.getByRole('listitem')
  await expect(rows).toHaveCount(2, { timeout: TIMEOUT })

  await expect(rows).toHaveText([
    /code-reviewerglobalReviews a diff.inherits model · Read, Grep/,
    /ticket-workersampleTakes one ticket.sonnet · all tools/,
  ])
  await expect(rows.getByRole('button')).toHaveCount(0)
})

/** A server on a free port of 127.0.0.1 answering `answer`; its address. */
async function listening(answer: Parameters<typeof createServer>[1]): Promise<{
  address: string
  server: Server
}> {
  const server = createServer(answer)
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done))
  const { port } = server.address() as AddressInfo
  return { address: `http://127.0.0.1:${String(port)}`, server }
}

async function closed(server: Server): Promise<void> {
  server.closeAllConnections()
  await new Promise<void>((done) => {
    server.close(() => {
      done()
    })
  })
}

test('e2e_a_card_says_whether_its_connection_answers', async ({ page }) => {
  const studio = await listening((request, response) => {
    if (request.url !== '/api/v0/models') {
      response.writeHead(404)
      response.end()
      return
    }
    response.writeHead(200, { 'content-type': 'application/json' })
    response.end(JSON.stringify({ data: [{ id: 'qwen3-coder', type: 'llm' }] }))
  })
  // A port that was free a moment ago and has nothing listening now.
  const nothing = await listening(() => undefined)
  await closed(nothing.server)
  const { served, stop } = await serve('recorded-runs')
  for (const connection of [
    { name: 'local', kind: 'lm-studio', base_url: studio.address, key_env: '' },
    { name: 'down', kind: 'lm-studio', base_url: nothing.address, key_env: '' },
    {
      name: 'cloud',
      kind: 'openrouter',
      base_url: 'https://openrouter.ai/api',
      key_env: 'OPENROUTER_WC378_API_KEY',
    },
  ]) {
    const result = await served.api('POST', '/api/connections', connection)
    expect(result.status, JSON.stringify(result.json)).toBe(200)
  }
  const agent = (name: string, connection: string, model: string) => ({
    name,
    runtime: 'claude',
    connection,
    model,
    roles: ['spec'],
  })
  await defineAgents(served, [
    agent('qwen', 'local', 'qwen3-coder'),
    agent('bonsai', 'local', 'prism-ml/bonsai-27b'),
    agent('gemma', 'down', 'google/gemma-4-e4b'),
    agent('granite', 'cloud', 'ibm/granite-4'),
    agent('muse', '', ''),
  ])
  const discovery = Promise.withResolvers<true>()
  await page.route('**/api/harnesses', async (route) => {
    await discovery.promise
    await route.continue()
  })
  try {
    await page.goto(`${served.url}/agents`)
    const card = (name: string) => page.getByRole('listitem', { name })
    await expect(card('qwen').getByText('Answers', { exact: true })).toBeVisible({
      timeout: TIMEOUT,
    })

    await expect(card('bonsai').getByText('Model not listed', { exact: true })).toBeVisible()
    await expect(card('gemma').getByText('Does not answer', { exact: true })).toBeVisible()
    await expect(card('granite').getByText('Key missing', { exact: true })).toBeVisible()
    await expect(
      card('muse').getByText('claude harness · harness login', { exact: true }),
    ).toBeVisible()
    await expect(card('muse').getByRole('button', { name: 'Check muse' })).toHaveCount(0)
    const order = await agentCards(page).evaluateAll((cards) =>
      cards.map((c) => c.getAttribute('aria-label')),
    )
    expect(order).toStrictEqual(['bonsai', 'gemma', 'granite', 'qwen', 'muse'])

    await closed(studio.server)
    const actions = page.getByLabel('More actions for qwen')
    await actions.scrollIntoViewIfNeeded()
    const before = await box(actions)
    await actions.click()
    discovery.resolve(true)
    await expect(page.getByText('Local harnesses', { exact: true })).toBeVisible()
    expect((await box(actions)).y).toBe(before.y)
    await page.getByRole('menuitem', { name: 'Check qwen' }).click()
    await expect(card('qwen').getByText('Does not answer', { exact: true })).toBeVisible({
      timeout: TIMEOUT,
    })
  } finally {
    discovery.resolve(true)
    await stop()
    await closed(studio.server)
  }
})

async function expectStartRefused(page: Page, served: Served, reason: string) {
  const created = await served.api('POST', '/api/tickets', {
    repository: 'sample',
    title: 'Verify the selected model',
    blocked: 'Awaiting manual start',
  })
  expect(created.status).toBe(201)
  const { id } = created.json as { id: string }
  await page.goto(`${served.url}/tickets/sample/${id}`)
  const result = page.waitForResponse(
    (response) => response.url().endsWith(`/${id}/runs`) && response.request().method() === 'POST',
  )
  await page
    .getByRole('region', { name: /^Agent/ })
    .getByRole('button', { name: 'Start agent' })
    .click()
  const response = await result
  expect(await response.text()).toContain(reason)
  await expect(toasts(page).getByText(reason)).toBeVisible({ timeout: TIMEOUT })
  expect(ticketRuns(served, id)).toHaveLength(0)
}

test('e2e_a_card_says_its_model_is_loaded_short', async ({ tracked: served, page }) => {
  const studio = await listening((request, response) => {
    if (request.url !== '/api/v0/models') {
      response.writeHead(404)
      response.end()
      return
    }
    const loaded = (id: string, context: number) => ({
      id,
      type: 'llm',
      state: 'loaded',
      max_context_length: 131_072,
      loaded_context_length: context,
    })
    response.writeHead(200, { 'content-type': 'application/json' })
    response.end(
      JSON.stringify({
        data: [loaded('ibm/granite-4.1-8b', 8192), loaded('qwen/qwen3.8-27b', 131_072)],
      }),
    )
  })

  for (const connection of [
    { name: 'local', kind: 'lm-studio', base_url: studio.address, key_env: '' },
  ]) {
    const result = await served.api('POST', '/api/connections', connection)
    expect(result.status, JSON.stringify(result.json)).toBe(200)
  }
  const agent = (name: string, model: string, role: string) => ({
    name,
    runtime: 'claude',
    connection: 'local',
    model,
    roles: [role],
  })
  await defineAgents(served, [
    agent('qwen', 'qwen/qwen3.8-27b', 'build'),
    agent('granite', 'ibm/granite-4.1-8b', 'spec'),
  ])
  try {
    await page.goto(`${served.url}/agents`)
    const card = (name: string) => page.getByRole('listitem', { name })
    await expect(card('granite').getByText('Context 8,192 of 64,000', { exact: true })).toBeVisible(
      { timeout: TIMEOUT },
    )
    await expect(card('qwen').getByText('Answers', { exact: true })).toBeVisible()
    const order = await agentCards(page).evaluateAll((cards) =>
      cards.map((c) => c.getAttribute('aria-label')),
    )
    expect(order).toStrictEqual(['granite', 'qwen'])

    await expectStartRefused(
      page,
      served,
      'connection local: ibm/granite-4.1-8b is loaded with context 8,192 of 64,000; load it with a larger context',
    )
  } finally {
    await served.api('POST', '/api/agents/stop')
    await closed(studio.server)
  }
})

test('e2e_an_agent_card_says_what_it_last_did', async ({ team, page }) => {
  const now = Math.floor(Date.now() / 1000)
  const ended = (id: string, agent: string, stage: string, ago: number, exit: number) => ({
    id,
    ticket_id: 2,
    ticket_key: 'CF-2',
    repository: 'sample',
    branch: '',
    worktree: '',
    stage,
    pid: NO_PROCESS,
    started_at: now - ago - 60,
    log: '',
    looping: false,
    agent,
    exit_code: exit,
    ended_at: now - ago,
  })
  seedRuns(team, [
    ended('r-bonsai', 'bonsai', 'build', 7500, 0),
    ended('r-gemma', 'gemma', 'spec', 842, 1),
    ended('r-granite', 'granite', 'spec', 3600, -15),
  ])
  await page.clock.setFixedTime(now * 1000)
  await page.goto(`${team.url}/agents`)
  const card = (name: string) => page.getByRole('listitem', { name })
  await card('qwen').waitFor({ timeout: TIMEOUT })

  await expect(card('qwen')).toContainText(/Last: CF-2 Spec, started \d+s ago, running/)
  await expect(card('bonsai')).toContainText('Last: CF-2 Build, ended 2.1h ago, finished')
  await expect(card('gemma')).toContainText('Last: CF-2 Spec, ended 14m ago, failed')
  await expect(card('granite')).toContainText('Last: CF-2 Spec, ended 1h ago, stopped')
  await expect(card('muse')).toContainText('No runs yet')
  await expect(card('muse').getByRole('link')).toHaveCount(0)
  await card('bonsai').getByRole('link', { name: 'CF-2' }).click()

  await expect(page).toHaveURL(`${team.url}/tickets/sample/CF-2`)
})

/** A Messages API answer: a call of `add` with 2 and 3 when `tools` are offered, else `text`. */
function messages(body: { tools?: unknown[] }, calls: boolean): object {
  const content = !calls
    ? [{ type: 'text', text: 'I would add them: 5.' }]
    : body.tools
      ? [{ type: 'tool_use', id: 't-1', name: 'add', input: { a: 2, b: 3 } }]
      : [{ type: 'text', text: '{"sum": 5}' }]
  return { type: 'message', role: 'assistant', model: 'm-1', content, stop_reason: 'end_turn' }
}

test('e2e_a_model_check_is_shown_and_holds_runs', async ({ tracked: served, page }) => {
  let calls = false
  const studio = await listening((request, response) => {
    let text = ''
    request.on('data', (chunk: Buffer) => (text += chunk.toString()))
    request.on('end', () => {
      response.writeHead(200, { 'content-type': 'application/json' })
      if (request.method === 'POST' && request.url === '/v1/messages') {
        response.end(JSON.stringify(messages(JSON.parse(text) as { tools?: unknown[] }, calls)))
      } else {
        response.end(
          JSON.stringify({
            data: [{ id: 'm-1', type: 'llm', loaded_context_length: 64_000 }],
          }),
        )
      }
    })
  })

  for (const connection of [
    { name: 'local', kind: 'lm-studio', base_url: studio.address, key_env: '' },
  ]) {
    const result = await served.api('POST', '/api/connections', connection)
    expect(result.status, JSON.stringify(result.json)).toBe(200)
  }
  await defineAgents(served, [
    { name: 'gemma', runtime: 'claude', connection: 'local', model: 'm-1', roles: ['spec'] },
  ])
  try {
    await page.goto(`${served.url}/agents`)
    const gemma = page.getByRole('listitem', { name: 'gemma' })
    await expect(gemma.getByText('Model check: not checked')).toBeVisible({ timeout: TIMEOUT })

    await gemma.getByLabel('More actions for gemma').click()
    await page.getByRole('menuitem', { name: 'Test model gemma' }).click()
    await expect(gemma).toContainText(/Model check: fails, .* ago, answered without a tool call/, {
      timeout: TIMEOUT,
    })
    await expectStartRefused(
      page,
      served,
      'agent gemma: m-1 failed its model check (answered without a tool call); test it again on the Agents page',
    )

    calls = true
    await page.goto(`${served.url}/agents`)
    await gemma.getByLabel('More actions for gemma').click()
    await page.getByRole('menuitem', { name: 'Test model gemma' }).click()
    await expect(gemma).toContainText(/Model check: passes, .* ago/, { timeout: TIMEOUT })
  } finally {
    await served.api('POST', '/api/agents/stop')
    await closed(studio.server)
  }
})

test('e2e_a_usage_limit_shows_on_the_ticket_and_agent_cards', async ({ team, page }) => {
  const now = Math.floor(Date.now() / 1000)
  seedRuns(team, [
    {
      id: 'r-limited',
      ticket_id: 3,
      ticket_key: 'CF-3',
      repository: 'sample',
      branch: '',
      worktree: '',
      stage: 'spec',
      pid: NO_PROCESS,
      started_at: now - 120,
      log: '',
      looping: true,
      agent: 'gemma',
      exit_code: 1,
      ended_at: now - 60,
      limited_until: now + 7200,
    },
  ])
  await page.clock.setFixedTime(now * 1000)
  await page.goto(`${team.url}/tickets`)
  const ticket = card(page, 'CF-3')
  await ticket.waitFor({ timeout: TIMEOUT })

  await expect(ticket).toContainText('Usage limit: resumes in 2h')
  await page.goto(`${team.url}/agents`)
  await expect(page.getByRole('listitem', { name: 'gemma' })).toContainText(
    'Last: CF-3 Spec, ended 1m ago, usage limit, resumes in 2h',
  )
})
