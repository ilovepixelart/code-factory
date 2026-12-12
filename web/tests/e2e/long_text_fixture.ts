// The CF-1290 style ticket and its neighbours for the long text spec (CF-1292): one 60 character
// token in each field a card, the panel and the list show, a merged ticket, and a session.

import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { Served, expect, git, seedSession, seedTickets, test as base } from './fixtures'

const token = (letter: string): string => letter.repeat(60)
const HASH = '61e69803928ab346da3b833c44980c74d9a37f44'
const TITLE = `Main fails web-unused at ${token('t')}`
const SOURCE = `automation:main-failed@${token('s')}`
const BRANCH = `ticket/${token('b').slice(7)}`
const LABEL = token('l')
const ASSIGNEE = token('a')
const SESSION = `s-${token('x')}`
const COMMAND = `cargo test ${'--flag '.repeat(40)}`.slice(0, 200)
const LONG_TOOL = `mcp__${token('m')}__call`
const AGENT = `agent-${token('g').repeat(2)}`.slice(0, 40)
const MODEL = `model-${token('o')}`
const CONNECTION = `connection-${token('c')}`.slice(0, 40)
const ADDRESS = `http://127.0.0.1:1/${'v1/'.repeat(23)}`.slice(0, 71)
export const PULL = 'https://github.com/owner/repo/pull/1185'
// Long enough that the ticket scrolls in its panel and as a page, with the hash in its text.
const DESCRIPTION = Array.from(
  { length: 30 },
  (_, n) => `Paragraph ${String(n)} of the failure on ${HASH}${token('d')}.\n\n`,
).join('')
export const WIDE = { width: 1440, height: 900 }
// The widths at which the properties sit as a column beside the content (CF-1293): the side panel
// from 1544 px (its container reaches 48rem), the ticket page from 1492 px.
export const PANEL_RAIL = { width: 1600, height: 900 }
export const PAGE_RAIL = { width: 1492, height: 900 }
export const SIZES = [WIDE, { width: 390, height: 844 }]
export const THEMES = ['light', 'dark']

export const test = base.extend<{ served: Served }>({
  served: async ({ served }, use, info) => {
    const root = info.outputPath('sample')
    mkdirSync(root, { recursive: true })
    git(root, 'init', '-b', 'main')
    git(root, 'commit', '--allow-empty', '-m', 'Initial commit')
    served.command(['halt'])
    served.command(['track', root])
    const ids = seedTickets(served, [
      {
        fields: {
          repository: 'sample',
          title: TITLE,
          type: 'bug',
          labels: [LABEL],
          assignee: ASSIGNEE,
          source: SOURCE,
          description: DESCRIPTION,
          caused_by: ['CF-1', 'CF-2'],
        },
        branch: BRANCH,
        delivery: [
          { kind: 'pull_request', url: PULL },
          { kind: 'merged_pull_request', url: PULL },
          { kind: 'pull_request', url: 'https://example.test/pull/9' },
        ],
      },
      {
        fields: { repository: 'sample', title: `Main fails web-unused at ${HASH}${token('h')}` },
        merged: true,
      },
    ])
    expect(ids).toStrictEqual(['CF-8', 'CF-9'])
    git(root, 'checkout', '-b', 'ticket/cf-9')
    writeFileSync(join(root, 'shipped.txt'), 'shipped\n')
    git(root, 'add', 'shipped.txt')
    git(root, 'commit', '-m', 'CF-9: ship it')
    git(root, 'checkout', 'main')
    git(
      root,
      'merge',
      '--no-ff',
      '-m',
      'Merge pull request #1185 from o/ticket/cf-9',
      'ticket/cf-9',
    )
    served.command(['metrics', 'refresh', '--repository', 'sample'])
    seedSession(served, SESSION, Date.now() / 1000, [
      { hook_event_name: 'SessionStart', cwd: root },
      { hook_event_name: 'UserPromptSubmit', cwd: root, prompt: COMMAND },
      ...['Bash', LONG_TOOL].map((name, i) => ({
        hook_event_name: 'PreToolUse',
        cwd: root,
        tool_name: name,
        tool_use_id: String(i),
        tool_input: { command: COMMAND },
      })),
    ])
    await use(served)
  },
})

/** The longest supported agent and connection names, with a long model and loopback address. */
export async function longAgents(served: Served): Promise<void> {
  expect(
    (
      await served.api('POST', '/api/connections', {
        name: CONNECTION,
        kind: 'custom',
        base_url: ADDRESS,
      })
    ).status,
  ).toBe(200)
  expect(
    (
      await served.api('POST', '/api/agent-definitions', {
        name: AGENT,
        runtime: 'claude',
        connection: CONNECTION,
        model: MODEL,
        roles: ['build'],
      })
    ).status,
  ).toBe(200)
}
