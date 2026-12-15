import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import RepositorySetupCheck from '@/components/RepositorySetupCheck.vue'
import { answer, stubFetch } from '../../support/board'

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

afterEach(() => vi.unstubAllGlobals())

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
  expect(page.text()).toContain('.code-factory/config.toml')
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
