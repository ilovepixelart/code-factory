import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import RepositorySetupCheck from '@/components/RepositorySetupCheck.vue'
import { answer, stubFetch } from '../../support/board'

afterEach(() => vi.unstubAllGlobals())

test('verification follows the returned run to its exact commit and allows a retry', async () => {
  let attempt = 0
  const calls = stubFetch((_url, init) => {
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
  await page.get('button').trigger('click')
  await flushPromises()
  expect(page.get('pre').text()).toBe('Missing manifest')
  expect(page.get('output[aria-label="Repository setup result"]').text()).toContain('12345678')
  await page.get('button').trigger('click')
  await flushPromises()
  expect(page.get('output[aria-label="Repository setup result"]').text()).toContain('passed')
  expect(page.find('pre').exists()).toBe(false)
  expect(calls.map((c) => c.url)).toEqual([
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
  await page.get('button').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('No main command configured')
  expect(page.get('button').attributes('disabled')).toBeUndefined()
  page.unmount()
})
