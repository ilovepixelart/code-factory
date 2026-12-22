// Run on demand with pnpm --dir web perf. The database and sign-in are the same
// disposable fixtures as the browser tests. Keep seeding out of all timings.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, seedTickets } from '../tests/e2e/fixtures'
import { test } from '../tests/e2e/tracked_board_fixture'
import budgets from './budgets.json' with { type: 'json' }

const TIMES = 5

const median = (times: number[]): number =>
  [...times].sort((a, b) => a - b)[Math.floor(times.length / 2)] ?? 0

/** Print each median beside its budget, keep them in the report, and return those over. */
function judged(kind: string, measured: Record<string, number>, budget: Record<string, number>) {
  const over: string[] = []
  for (const [name, ms] of Object.entries(measured)) {
    const limit = budget[name] ?? 0
    const verdict = ms > limit ? 'OVER' : 'ok'
    console.log(
      `${kind.padEnd(6)} ${name.padEnd(28)} ${ms.toFixed(0).padStart(7)} ms  budget ${String(limit).padStart(6)}  ${verdict}`,
    )
    if (ms > limit) over.push(`${name}: ${ms.toFixed(0)} ms, budget ${String(limit)} ms`)
  }
  const directory = test.info().project.outputDir
  mkdirSync(directory, { recursive: true })
  const path = join(directory, 'perf.json')
  const report = existsSync(path) ? (JSON.parse(readFileSync(path, 'utf8')) as object) : {}
  writeFileSync(path, `${JSON.stringify({ ...report, [kind]: measured }, null, 2)}\n`)
  return over
}

/** Only elements rendered after the first successful read count as content. */
const CONTENT: Record<keyof typeof budgets.pages, string> = {
  '/tickets': '[data-ticket]',
  '/inbox': '#inbox-region',
  '/agents': '#agents-heading',
  '/analytics': 'section[aria-label="At a glance"]',
  '/archive': '#archive-table',
  '/memory': '[data-memory-meter]',
  '/': '#sessions-region',
}

test.describe('the populated board', () => {
  test.beforeAll(({ api }) => {
    const records = Array.from({ length: 500 }, (_, i) => ({
      fields: {
        repository: 'sample',
        title: `Sample ticket ${String(i)}`,
        description: 'Detail. '.repeat(100),
      },
      branch: i < 50 ? '' : `ticket/fixture-${String(i)}`,
      merged: i >= 100,
      archived: i >= 100,
    }))
    expect(seedTickets(api, records)).toHaveLength(records.length)
  })

  test("the board's reads answer within their budgets", async ({ api, request }) => {
    const measured: Record<string, number> = {}
    for (const path of Object.keys(budgets.reads)) {
      const times: number[] = []
      for (let i = 0; i <= TIMES; i++) {
        const began = performance.now()
        const answer = await request.get(api.url + path)
        if (i > 0) times.push(performance.now() - began)
        expect(answer.status(), path).toBe(200)
        await answer.dispose()
      }
      measured[path] = median(times)
    }
    expect(judged('reads', measured, budgets.reads)).toEqual([])
  })

  test('the pages show their content within their budgets', async ({ api, browser }) => {
    const measured: Record<string, number> = {}
    for (const [path, selector] of Object.entries(CONTENT)) {
      const times: number[] = []
      for (let i = 0; i <= TIMES; i++) {
        const context = await browser.newContext()
        try {
          const page = await context.newPage()
          const began = performance.now()
          await page.goto(api.url + path)
          await page.locator(selector).first().waitFor({ timeout: 60_000 })
          if (i > 0) times.push(performance.now() - began)
        } finally {
          await context.close()
        }
      }
      measured[path] = median(times)
    }
    expect(judged('pages', measured, budgets.pages)).toEqual([])
  })
})

test.use({ trackedSample: 'empty' })

test('a run starts within its budget', async ({ tracked }) => {
  // This fixture supplies a local Git repository and an inert harness on PATH.
  const created = await tracked.api('POST', '/api/tickets', {
    repository: 'sample',
    title: 'Measure a manual start',
    blocked: 'Wait for an explicit start',
  })
  expect(created.status).toBe(201)
  const { id } = created.json as { id: string }
  try {
    const began = performance.now()
    const answer = await tracked.api('POST', `/api/tickets/sample/${id}/runs`, {})
    const took = performance.now() - began
    expect(answer.status).toBe(201)
    expect(judged('runs', { start: took }, { start: budgets.run_start })).toEqual([])
  } finally {
    await tracked.api('POST', '/api/agents/stop')
  }
})
