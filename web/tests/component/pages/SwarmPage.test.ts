import { flushPromises, mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import SwarmPage from '@/pages/SwarmPage.vue'

test('distinguishes offline work, blocked checkouts and shared connection limits', async () => {
  const machine = {
    name: 'alice',
    version: '0.4.0',
    schema_revision: 'revision',
    online: true,
    last_seen: '2026-12-16T11:00:00Z',
    agents: ['writer (codex)'],
    runtimes: ['codex'],
    unavailable_agents: ['reviewer'],
    missing_credentials: ['reviewer'],
    connection_limit: 6,
    slots: 2,
    running: [],
    waiting: ['CF-3 · Missing git'],
    cost: 0,
    repositories: [
      {
        name: 'frontend',
        commit: 'abc',
        revision: 'def',
        lockfile: '123',
        slots: 2,
        sandbox: true,
        tools: ['git'],
        dependencies: 'Not verified',
        blockers: ['Missing pnpm'],
        budget: 25,
      },
    ],
  }
  vi.stubGlobal(
    'fetch',
    vi.fn(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            local: 'alice',
            clients: 5,
            connection_limit: 8,
            reserved: 2,
            headroom: 1,
            unknown: 0,
            machines: [
              machine,
              {
                ...machine,
                name: 'bob',
                agents: [],
                runtimes: [],
                online: false,
                running: ['frontend/CF-7 · build · writer'],
              },
            ],
          }),
          { headers: { 'content-type': 'application/json' } },
        ),
      ),
    ),
  )
  const page = mount(SwarmPage)
  await flushPromises()
  const text = page.text()
  expect(text).toContain('1 / 2')
  expect(text).toContain('Missing pnpm')
  expect(text).toContain('Check local credentials for reviewer')
  expect(text).toContain('No available agents')
  expect(text).toContain('Unavailable for dispatch')
  expect(text).toContain('Reconnect the owning machine')
  expect(text).toContain('Combined pools')
  expect(text).toContain('CF-3')
  expect(text).toContain('frontend/CF-7')
  page.unmount()
  vi.unstubAllGlobals()
})
