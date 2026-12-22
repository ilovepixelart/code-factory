import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import RepositorySetupCheck from '@/components/RepositorySetupCheck.vue'
import { answer, stubFetch } from '../../support/board'
import { named } from '../../support/overlay'

const report = {
  commit: '123456789abc',
  projects: [
    {
      manifest: 'web/package.json',
      stack: ['Vue'],
      manager: 'pnpm',
      commands: ['pnpm run test'],
      warning: '',
    },
  ],
  ci: ['GitHub Actions'],
  skills: 2,
  omitted: 0,
  setup: false,
  ticket_check: true,
  main_check: true,
  containment: 'srt',
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const previous = {
  id: 8,
  commit: report.commit,
  state: 'finished',
  verdict: 'failed',
  diagnostic: 'Fixture failed',
  finished_at: '2026-02-22T12:00:00Z',
}

test('inspection recovers diagnostics only for the matching run and drops them on a new scan', async () => {
  let latest: number | null = 8
  const requests = stubFetch((url) =>
    url.endsWith('/setup-report')
      ? answer({ ...report, latest_check_id: latest })
      : answer(previous),
  )
  const page = mount(RepositorySetupCheck, { props: { repository: 'app' } })
  await flushPromises()
  expect(page.get('pre').text()).toBe('Fixture failed')
  expect(page.get('time').attributes('datetime')).toBe(previous.finished_at)
  expect(named(page, 'Retry app checks').attributes('disabled')).toBeUndefined()
  latest = null
  await named(page, 'Scan again').trigger('click')
  await flushPromises()
  expect(page.find('pre').exists()).toBe(false)
  expect(named(page, 'Verify app checks').exists()).toBe(true)
  expect(requests.every((r) => r.method === 'GET')).toBe(true)
  page.unmount()
})

test('failed, forbidden and mismatched status reads never start another verification or show foreign logs', async () => {
  let attempt = 0
  const requests = stubFetch((url) => {
    if (url.endsWith('/setup-report')) return answer({ ...report, latest_check_id: 8 })
    attempt++
    if (attempt === 1) return answer({ detail: 'hidden' }, 403)
    if (attempt === 2) return answer({ ...previous, commit: 'old' })
    if (attempt === 3) return answer({ ...previous, id: 9 })
    return answer({ ...previous, state: 'lost', verdict: null, diagnostic: '' })
  })
  const page = mount(RepositorySetupCheck, { props: { repository: 'app' } })
  await flushPromises()
  for (let i = 0; i < 3; i++) {
    expect(page.text()).not.toContain('Fixture failed')
    expect(page.text()).toContain('Could not read the check status')
    expect(page.get('button').attributes('disabled')).toBeDefined()
    await named(page, 'Read status again').trigger('click')
    await flushPromises()
  }
  expect(page.text()).toContain('interrupted')
  expect(requests.every((r) => r.method === 'GET')).toBe(true)
  page.unmount()
})

test('an active check recovers after a missed socket event and stops polling at a terminal state', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  let reads = 0
  const calls = stubFetch((url) => {
    if (url.endsWith('/setup-report')) return answer({ ...report, latest_check_id: 8 })
    if (++reads === 1)
      return answer({ ...previous, state: 'running', verdict: null, diagnostic: '' })
    return answer({ ...previous, verdict: 'no_verdict', diagnostic: '' })
  })
  const page = mount(RepositorySetupCheck, { props: { repository: 'app' } })
  await flushPromises()
  expect(page.text()).toContain('running')
  expect(page.get('button').attributes('disabled')).toBeDefined()
  await vi.advanceTimersByTimeAsync(5100)
  await flushPromises()
  expect(page.text()).toContain('no verdict')
  expect(page.text()).toContain('no diagnostic')
  await vi.advanceTimersByTimeAsync(15000)
  expect(reads).toBe(2)
  expect(calls.every((r) => r.method === 'GET')).toBe(true)
  page.unmount()
})

test('an ambiguous start requires a scan before another submission', async () => {
  let started = false
  const calls = stubFetch((url, init) => {
    if (url.endsWith('/setup-report'))
      return answer({ ...report, latest_check_id: started ? 8 : null })
    if (init?.method === 'POST') {
      started = true
      return answer({}, 503)
    }
    return answer(previous)
  })
  const page = mount(RepositorySetupCheck, { props: { repository: 'app' } })
  await flushPromises()
  await page.get('button').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('start was not confirmed')
  expect(page.get('button').attributes('disabled')).toBeDefined()
  await named(page, 'Scan again').trigger('click')
  await flushPromises()
  expect(page.get('pre').text()).toBe('Fixture failed')
  expect(calls.filter((r) => r.method === 'POST')).toHaveLength(1)
  page.unmount()
})

test('verification follows the returned run to its exact commit and allows a retry', async () => {
  let attempt = 0
  const calls = stubFetch((_url, init) => {
    if (_url.endsWith('/setup-report')) return answer(report)
    if (init?.method === 'POST') {
      attempt++
      return answer({ id: attempt, commit: '123456789abc', state: 'queued', verdict: null })
    }
    return answer({
      id: attempt,
      commit: '123456789abc',
      state: 'finished',
      verdict: attempt === 1 ? 'failed' : 'passed',
      diagnostic: attempt === 1 ? 'Missing manifest' : '',
    })
  })
  const page = mount(RepositorySetupCheck, { props: { repository: 'sample' } })
  await flushPromises()
  await page.get('button').trigger('click')
  await flushPromises()
  expect(page.get('pre').text()).toBe('Missing manifest')
  expect(page.get('output[aria-label="Repository setup result"]').text()).toContain('12345678')
  await flushPromises()
  await page.get('button').trigger('click')
  await flushPromises()
  expect(page.get('output[aria-label="Repository setup result"]').text()).toContain('passed')
  expect(page.find('pre').exists()).toBe(false)
  expect(calls.map((c) => c.url)).toEqual([
    '/api/repositories/sample/setup-report',
    '/api/repositories/sample/setup-checks',
    '/api/repositories/sample/setup-checks/1',
    '/api/repositories/sample/setup-checks',
    '/api/repositories/sample/setup-checks/2',
  ])
  page.unmount()
})

test('a refused check leaves the button available and explains why', async () => {
  stubFetch(() => answer({ detail: 'No main command configured' }, 409))
  const page = mount(RepositorySetupCheck, { props: { repository: 'sample' } })
  await flushPromises()
  await page.get('button').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('No main command configured')
  expect(page.get('button').attributes('disabled')).toBeUndefined()
  page.unmount()
})

test('scanning gives guidance without launching checks and picks up configuration changes', async () => {
  let configured = false
  const calls = stubFetch(() => answer({ ...report, main_check: configured }))
  const page = mount(RepositorySetupCheck, { props: { repository: 'sample' } })
  await flushPromises()
  expect(page.text()).toContain('pnpm run test')
  expect(page.text()).toContain('Repository settings')
  expect(page.get('button').attributes('disabled')).toBeDefined()
  configured = true
  await page.get('button + button').trigger('click')
  await flushPromises()
  expect(page.get('button').attributes('disabled')).toBeUndefined()
  expect(calls.map((c) => c.url)).toEqual(Array(2).fill('/api/repositories/sample/setup-report'))
  page.unmount()
})

test('a missing tip blocks verification', async () => {
  stubFetch(() => answer({ ...report, commit: null }))
  const page = mount(RepositorySetupCheck, { props: { repository: 'empty' } })
  await flushPromises()
  expect(page.text()).toContain('Commit or fetch')
  expect(page.get('button').attributes('disabled')).toBeDefined()
  page.unmount()
})

test('missing tools block creating a starter until a new scan finds them', async () => {
  let installed = false
  const calls = stubFetch(() =>
    answer({
      ...report,
      can_create: true,
      main_check: false,
      recommendation: { manifest: 'web/package.json', reason: 'Project tests', config: '[checks]' },
      environment: {
        found: installed ? ['node', 'pnpm'] : ['node'],
        missing: installed ? [] : ['pnpm'],
        advice: ['Review private registry access.'],
      },
    }),
  )
  const page = mount(RepositorySetupCheck, { props: { repository: 'sample' } })
  await flushPromises()
  expect(page.text()).toContain('Missing tools · pnpm')
  expect(page.text()).toContain('Review private registry access.')
  expect(page.get('button').attributes('disabled')).toBeDefined()
  installed = true
  await page.get('button[variant="outline"], button[data-variant="outline"]').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('node, pnpm')
  expect(page.text()).not.toContain('Missing tools')
  expect(page.get('button').attributes('disabled')).toBeUndefined()
  expect(calls.map((c) => c.url)).toEqual(Array(2).fill('/api/repositories/sample/setup-report'))
  page.unmount()
})
