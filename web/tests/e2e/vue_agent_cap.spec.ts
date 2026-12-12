// CF-407 acceptance flow: a claude run's tokens reach the board while it works, through the
// telemetry address the board gives each run, so its card's meter moves and the run is stopped at
// its cap. The stand-in for claude reports its model requests as claude's OpenTelemetry export
// does: an OTLP JSON `claude_code.api_request` event, tagged with the run, to the logs endpoint,
// with the run's token in the header its logs export is given.

import { writeFileSync } from 'node:fs'
import { TIMEOUT, expect, ticketRuns } from './fixtures'
import { test } from './tracked_board_fixture'

/**
 * How long the follower may take to stop a run at its cap once its tokens are recorded: it passes
 * within 2 s of a change, but a change that lands during a pass waits for the next one at its
 * floor of 30 s (`FLOOR`, the follower pass minimum), and that pass takes seconds
 * on a loaded machine.
 */
// The follower's 30 s floor plus TIMEOUT, written as one number for the wait-limit guard.
const HALTED = 40_000

/** A stand-in that reports one request, waits for `go`, reports a second, then works on. */
function standIn(go: string): string {
  const event = JSON.stringify({
    resourceLogs: [
      {
        scopeLogs: [
          {
            logRecords: [
              {
                body: { stringValue: 'claude_code.api_request' },
                attributes: [
                  { key: 'input_tokens', value: { intValue: 500_000 } },
                  { key: 'output_tokens', value: { intValue: 100_000 } },
                ],
              },
            ],
          },
        ],
      },
    ],
  })
  return [
    '#!/bin/sh',
    'set -eu',
    `body='${event}'`,
    'token="${OTEL_EXPORTER_OTLP_LOGS_HEADERS#x-code-factory-token=}"',
    'report() { until curl --max-time 2 -sf -o /dev/null -H "content-type: application/json" -H "x-code-factory-token: $token" --data "$body" "$OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"; do sleep 0.2; done; }',
    'report',
    `while [ ! -e '${go}' ]; do sleep 0.2; done`,
    'report',
    'exec sleep 60',
  ].join('\n')
}

test.use({
  trackedSample: 'empty',
  harnessScript: async ({}, use, info) => use(standIn(info.outputPath('continue'))),
})

test('e2e_a_claude_runs_tokens_move_on_its_card', async ({ tracked, page }) => {
  test.setTimeout(60_000 + HALTED)
  const writer = await tracked.api('POST', '/api/agent-definitions', {
    name: 'writer',
    runtime: 'claude',
    roles: ['spec'],
    max_tokens: 1_000_000,
    max_seconds: 3600,
  })
  expect(writer.status, JSON.stringify(writer.json)).toBe(200)
  const created = await tracked.api('POST', '/api/tickets', {
    repository: 'sample',
    title: 'Exercise the token cap',
    blocked: 'Waiting for explicit start',
  })
  expect(created.status).toBe(201)
  const { id } = created.json as { id: string }
  try {
    await page.goto(`${tracked.url}/tickets/sample/${id}`)
    await page.getByRole('button', { name: 'Start agent' }).click()
    await expect(page.getByText('Iteration 1 on Spec')).toBeVisible()
    await page.goto(`${tracked.url}/agents`)
    const card = page.getByRole('listitem', { name: 'writer', exact: true })
    await expect(
      card.getByRole('button', { name: /writer tokens, 600 ?k of 1 ?M tokens/i }),
    ).toBeVisible({ timeout: TIMEOUT })
    await expect(card.getByText('claude reports tokens when its run ends')).toHaveCount(0)
    writeFileSync(test.info().outputPath('continue'), '')
    await expect
      .poll(() => ticketRuns(tracked, id), { timeout: HALTED })
      .toMatchObject([
        {
          agent: 'writer',
          halted: 'stopped at its cap: writer 1,200,000 of 1,000,000 tokens',
          tokens: 1_200_000,
        },
      ])
    await expect(card).toContainText('over limit', { timeout: TIMEOUT })
  } finally {
    await tracked.api('POST', '/api/agents/stop')
  }
})
