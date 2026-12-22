import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import { answer, stubFetch } from '../../support/board'
import ProviderAccess from '@/components/ProviderAccess.vue'
import { catalog, type Provider } from '@/lib/gitProviders'

const provider: Provider = {
  id: 'north',
  host: 'github',
  namespace: 'org',
  token_set: true,
  revision: 'a'.repeat(64),
  repository_count: 2,
}
const remote = 'https://github.com/org/shop'
const report = { revision: provider.revision, visible: 1, linked_visible: 1 }
function render() {
  return mount(ProviderAccess, {
    props: { provider, disabled: false },
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
}
afterEach(() => vi.unstubAllGlobals())

test('visible and linked repositories are different measures and a retry replaces a failed check', async () => {
  const replies = [
    answer(report),
    answer({ detail: 'secret-canary' }, 503),
    answer({ ...report, visible: 2, linked_visible: 2 }),
    answer({ ...report, visible: 0, linked_visible: 0 }),
  ]
  const calls = stubFetch(() => replies.shift() ?? answer({}, 500))
  const row = render()
  await flushPromises()
  expect(row.getComponent(RouterLinkStub).props('to')).toEqual({
    path: '/repositories',
    query: { provider: 'north' },
  })
  expect(row.text()).toContain('2 linked repositories')
  expect(row.text()).not.toContain('Last checked')
  expect(calls).toHaveLength(0)
  for (const phrase of [
    '1 repository visible',
    'Could not list repositories',
    '2 repositories visible',
    'No repositories visible',
  ]) {
    await row.get('button').trigger('click')
    await flushPromises()
    expect(row.text()).toContain(phrase)
    expect(row.text()).toContain('Last checked')
    expect(row.text()).not.toContain('secret-canary')
    expect(row.text()).not.toContain(remote)
  }
  expect(calls).toHaveLength(4)
  expect(
    calls.every(({ url, method }) => method === 'GET' && url === '/api/git-providers/north/access'),
  ).toBe(true)
  row.unmount()
})

test('an old connection check cannot appear under a changed account or token', async () => {
  let release: (response: Response) => void = () => undefined
  const calls = stubFetch(() => new Promise<Response>((done) => (release = done)))
  const row = render()
  await row.get('button').trigger('click')
  await flushPromises()
  expect(row.get('button').element.disabled).toBe(true)
  expect(row.text()).toContain('Checking…')
  await row.setProps({ provider: { ...provider, revision: 'b'.repeat(64), repository_count: 0 } })
  release(answer(report))
  await flushPromises()
  expect(row.text()).not.toContain('Last checked')
  expect(row.text()).toContain('No linked repositories')
  expect(row.get('button').element.disabled).toBe(false)
  expect(calls).toHaveLength(1)
  row.unmount()
})

test('a stale server revision never confirms visibility for the current provider', async () => {
  stubFetch(() => answer({ ...report, revision: 'stale' }))
  const row = render()
  await row.get('button').trigger('click')
  await flushPromises()
  expect(row.text()).toContain('Provider changed')
  expect(row.text()).not.toContain('repository visible')
  row.unmount()
})

test.each([
  [403, 'Sign in to Factory'],
  [409, 'Edit this provider'],
] as const)('provides safe guidance on %i', async (status, message) => {
  stubFetch(() => answer({ detail: 'secret-canary' }, status))
  const row = render()
  await row.get('button').trigger('click')
  await flushPromises()
  expect(row.text()).toContain(message)
  expect(row.text()).not.toContain('secret-canary')
  row.unmount()
})

test.each([
  null,
  'http://example.org/test',
  'https://user:fixture@github.com/a/b',
  remote + '?token=fixture',
  remote + '/%ZZ',
])('refuses malformed or credential-bearing catalog rows', async (value) => {
  stubFetch(() => answer([value]))
  await expect(catalog('id', new AbortController().signal)).rejects.toThrow(
    'Invalid repository catalog',
  )
})
