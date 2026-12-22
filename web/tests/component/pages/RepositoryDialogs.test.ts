import { chooseManaged } from '../../support/managed'
import { flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import { test, expect, afterEach, vi } from 'vitest'
import { INLINE, isOpen, named } from '../../support/overlay'
import { testQueryClient } from '../../support/unstubbed-fetch'
import { answer, stubFetch } from '../../support/board'
import RepositoriesPage from '@/pages/RepositoriesPage.vue'
import { NEW_TICKET } from '@/lib/openTicket'

const checkout = { name: 'inventory', commit: 'abc', environment_failed: false, blockers: [] }
const report = { repositories: [checkout], unavailable_agents: [] }
const original = {
  origin: null,
  revision: 4,
  config: '# original',
  allow_override: false,
  override_keys: [],
  problem: '',
}
const provider = { id: '1', namespace: 'northwind', host: 'github', token_set: true }
const remote = 'https://github.com/northwind/inventory'
let page: VueWrapper
const newTicket = vi.fn()
async function start(action: string) {
  page = mount(RepositoriesPage, {
    attachTo: document.body,
    global: {
      provide: { [NEW_TICKET]: newTicket },
      stubs: {
        SchedulerPass: true,
        RouterLink: RouterLinkStub,
        Teleport: { ...INLINE.Teleport, inheritAttrs: false },
      },
    },
  })
  await flushPromises()
  await click(action)
}
async function click(action: string) {
  await named(page, action).trigger('click')
  await flushPromises()
}
afterEach(() => {
  page.unmount()
  vi.unstubAllGlobals()
})

test('a readiness refresh can remove the filtered row without discarding its open editor', async () => {
  const sent = stubFetch((url) => {
    if (url.endsWith('/project-health'))
      return answer({ ...report, repositories: [{ ...checkout, blockers: ['Missing tool'] }] })
    return answer(url.endsWith('/project-options') ? [] : original)
  })
  await start('Needs attention (1)')
  await click('Repository settings for inventory')
  await page.get('textarea').setValue('# draft')
  testQueryClient().setQueryData(['project-health'], report)
  await flushPromises()
  expect(page.text()).not.toContain('Missing tool')
  expect(isOpen(page)).toBe(true)
  expect(page.get('textarea').element.value).toBe('# draft')
  await click('Cancel')
  expect(isOpen(page)).toBe(false)
  expect(sent.every((request) => request.method === 'GET')).toBe(true)
})

test('settings can recover, ignore a cancelled read and refresh the report after saving', async () => {
  let release: (response: Response) => void = () => undefined
  const pending = new Promise<Response>((done) => (release = done))
  let reads = 0
  const sent = stubFetch((url, init) => {
    if (url.endsWith('/project-health')) return answer(report)
    if (url.endsWith('/project-options')) return answer([])
    if (url.endsWith('/repository-sources')) return answer({ inventory: null })
    if (init?.method === 'POST') return answer(original)
    reads++
    if (reads === 1) return answer({ detail: 'Unavailable' }, 503)
    if (reads === 2) return pending
    return answer(original)
  })
  await start('Repository settings for inventory')
  expect(page.get('[role="dialog"]').text()).toContain('Unavailable')
  await click('Try again')
  expect(page.text()).toContain('Loading settings')
  await click('Cancel')
  await click('Repository settings for inventory')
  await page.get('textarea').setValue('# new')
  release(answer({ ...original, revision: 3, config: '# stale' }))
  await flushPromises()
  expect(page.get('textarea').element.value).toBe('# new')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.filter((request) => request.method === 'POST')).toEqual([
    {
      method: 'POST',
      url: '/api/projects/inventory/settings',
      body: { revision: 4, config: '# new', allow_override: false },
    },
  ])
  expect(isOpen(page)).toBe(false)
  expect(sent.filter((request) => request.url === '/api/project-health')).toHaveLength(2)
})

test('repository lookup distinguishes a failed request from no access and links to providers', async () => {
  let attempts = 0
  stubFetch((url) => {
    if (url.endsWith('/project-health')) return answer(report)
    if (url.endsWith('/git-providers')) return answer([provider])
    if (url.endsWith('/repository-sources')) return answer({ inventory: null })
    return ++attempts === 1 ? answer({}, 503) : answer([])
  })
  await start('Add repository')
  await chooseManaged(page, '#managed-provider', '1')
  expect(page.text()).toContain('Cannot list repositories')
  await click('Try again')
  expect(page.text()).toContain('no visible repositories')
  expect(named(page, 'Clone and add').element.disabled).toBe(true)
  const link = page
    .findAllComponents(RouterLinkStub)
    .find((item) => item.text() === 'Manage Git providers')
  expect(link?.props('to')).toBe('/git-providers')
  expect(attempts).toBe(2)
  await page.get('[role="dialog"] a').trigger('click', { ctrlKey: true })
  expect(isOpen(page)).toBe(true)
  await page.get('[role="dialog"] a').trigger('click')
  await flushPromises()
  expect(isOpen(page)).toBe(false)
})

test('adding a healthy repository exits the attention filter and refreshes readiness', async () => {
  let added = false
  stubFetch((url) => {
    if (url.endsWith('/project-health'))
      return answer({
        ...report,
        repositories: added ? [{ ...checkout, name: 'api' }, checkout] : [],
      })
    if (url.endsWith('/git-providers')) return answer([provider])
    if (url.endsWith('/repositories')) return answer([remote])
    if (url.endsWith('/repository-sources')) return answer(added ? { inventory: '1' } : {})
    added = true
    return answer({ name: 'inventory' })
  })
  await start('Needs attention (0)')
  await click('Add repository')
  await chooseManaged(page, '#managed-provider', '1')
  expect(named(page, 'Clone and add').element.disabled).toBe(true)
  await chooseManaged(page, '#managed-origin', remote)
  expect(named(page, 'Clone and add').element.disabled).toBe(false)
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(isOpen(page)).toBe(false)
  const first = page.get('[aria-label="Repositories"] [role="listitem"]')
  expect(first.text()).toContain('inventory')
  expect(first.text()).toContain('Just added')
  await click('New ticket for inventory')
  expect(newTicket).toHaveBeenCalledWith('inventory')
  expect(named(page, 'Needs attention (0)').attributes('aria-pressed')).toBe('false')
})
