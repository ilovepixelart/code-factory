import { expect, test } from 'vitest'
import { turnEvidence } from '@/lib/turnEvidence'
import type { Entry } from '@/lib/sessions'

function call(title: string, seq: number): Entry {
  return {
    kind: 'tool',
    title,
    seq,
    detail: 'private payload',
    at: 1,
    agent_id: null,
    status: 'done',
    duration_seconds: 1,
  }
}
test('groups requests by observable event type and agent scope only', () => {
  expect(
    turnEvidence([
      call('Read', 1),
      call('Read', 2),
      { ...call('Skill', 3), status: 'denied' },
      call('Grep', 4),
      call('Glob', 5),
      call('WebFetch', 6),
      call('WebSearch', 7),
      { ...call('mcp__private__read', 8), agent_id: 'private id' },
    ]),
  ).toEqual([
    { label: 'File read requests', sequences: [1, 2], failed: 0 },
    { label: 'Skill requests', sequences: [3], failed: 1 },
    { label: 'Search requests', sequences: [4, 5], failed: 0 },
    { label: 'Web requests', sequences: [6, 7], failed: 0 },
    { label: 'MCP requests · subagent', sequences: [8], failed: 0 },
  ])
})
test('does not classify masked, malformed or unrelated entries from their payload', () => {
  expect(
    turnEvidence([
      call('mcp__[redacted]__read', 1),
      call('Read', -1),
      call('Read', NaN),
      call('Bash', 3),
      { ...call('Read', 4), kind: 'notification' },
      call('', 5),
    ]),
  ).toEqual([])
})

test('rejects incomplete MCP coordinates and handles long separator runs', () => {
  const names = [
    'mcp__server__',
    'mcp____list',
    'mcp__server',
    'mcp__server' + '_'.repeat(120000) + '!',
  ]
  expect(turnEvidence(names.map(call))).toEqual([])
})
