// CF-1036: read the active agent's real log, then update on the next usage event.
import { writeFileSync } from 'node:fs'
import { defineAgents, expect } from './fixtures'
import { test } from './tracked_board_fixture'

function request(id: string): string {
  const message = {
    id,
    content: ['Read', 'Read', 'Edit'].map((name, i) => ({
      type: 'tool_use',
      id: id + String(i),
      name,
      input: {},
    })),
    usage: { input_tokens: 100, output_tokens: 5 },
  }
  return JSON.stringify({ type: 'assistant', message })
}

function harness(go: string): string {
  const event = {
    body: { stringValue: 'claude_code.api_request' },
    attributes: [
      { key: 'input_tokens', value: { intValue: 100 } },
      { key: 'output_tokens', value: { intValue: 5 } },
    ],
  }
  const payload = JSON.stringify({ resourceLogs: [{ scopeLogs: [{ logRecords: [event] }] }] })
  return [
    '#!/bin/sh',
    'set -eu',
    'token="${OTEL_EXPORTER_OTLP_LOGS_HEADERS#x-code-factory-token=}"',
    `report() { curl --max-time 5 -sf -o /dev/null -H "content-type: application/json" -H "x-code-factory-token: $token" --data '${payload}' "$OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"; }`,
    `echo '${request('one')}'`,
    'report',
    `while [ ! -e '${go}' ]; do sleep 0.2; done`,
    `echo '${request('two')}'`,
    'report',
    'exec sleep 60',
  ].join('\n')
}
test.use({
  trackedSample: 'empty',
  harnessScript: async ({}, use, info) => use(harness(info.outputPath('continue'))),
})

test('e2e_a_running_run_shows_its_progress', async ({ tracked, page }) => {
  await defineAgents(tracked, [
    { name: 'writer', roles: ['spec'], runtime: 'claude', max_tokens: 1000000 },
  ])
  const created = await tracked.api('POST', '/api/tickets', {
    repository: 'sample',
    title: 'Check progress',
    blocked: 'Manual start',
  })
  expect(created.status).toBe(201)
  const { id } = created.json as { id: string }
  try {
    await page.goto(`${tracked.url}/tickets/sample/${id}`)
    await page.getByRole('button', { name: 'Start agent' }).click()
    const progress = page.getByLabel('Run progress')
    await expect(progress).toContainText('3 tool calls: 2 read, 1 changed file, 0 other')
    await expect(progress).toContainText('105 tokens so far')
    await expect(progress).toContainText(/last activity \d+s ago/)
    writeFileSync(test.info().outputPath('continue'), '')
    await expect(progress).toContainText('6 tool calls: 4 read, 2 changed files, 0 other')
    await expect(progress).toContainText('210 tokens so far')
  } finally {
    await tracked.api('POST', '/api/agents/stop')
  }
})
