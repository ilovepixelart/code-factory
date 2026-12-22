import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import FirstRun from '@/components/FirstRun.vue'
import { NEW_TICKET } from '@/lib/openTicket'
import { answer, stubFetch } from '../../support/board'
import { named } from '../../support/overlay'

afterEach(() => vi.unstubAllGlobals())

test('only the selected repository is inspected and carried into the first ticket', async () => {
  const open = vi.fn()
  const commit = 'abc1234567'
  const requests = stubFetch((url) => {
    if (url === '/api/repositories') return answer(['shop', 'web', 'billing'])
    if (url.endsWith('/setup-report')) {
      const checked = url.includes('/shop/')
      return answer({
        commit,
        ci: [],
        projects: [],
        main_check: checked,
        latest_check_id: checked ? 7 : null,
      })
    }
    if (url.endsWith('/setup-checks/7'))
      return answer({ id: 7, commit, state: 'finished', verdict: 'passed' })
    return answer({ connections: [] })
  })
  const page = mount(FirstRun, {
    global: { stubs: { RouterLink: RouterLinkStub }, provide: { [NEW_TICKET]: open } },
  })
  try {
    await flushPromises()
    const reports = () =>
      requests.map(({ url }) => url).filter((url) => url.endsWith('/setup-report'))
    const result = '[aria-label="Repository setup result"]'
    expect(reports()).toEqual(['/api/repositories/shop/setup-report'])
    expect(page.get(result).text()).toContain('passed')
    await named(page, 'web').trigger('click')
    await flushPromises()
    expect(reports()).toEqual([
      '/api/repositories/shop/setup-report',
      '/api/repositories/web/setup-report',
    ])
    expect(page.find(result).exists()).toBe(false)
    expect(page.text()).toContain('web · Repository setup')
    await page.get('[data-step="file"] button').trigger('click')
    expect(open).toHaveBeenCalledWith('web')
  } finally {
    page.unmount()
  }
})

test('an unavailable repository list can be retried while local tools remain visible', async () => {
  let available = false
  stubFetch((url) => {
    if (url === '/api/harnesses/codex/verify') return answer({ version: '0.123.0' })
    if (url === '/api/repositories') return available ? answer(['shop']) : answer({}, 503)
    if (url === '/api/harnesses') return answer({ claude: false, codex: true })
    return answer({ connections: [] })
  })
  const page = mount(FirstRun, { global: { stubs: { RouterLink: RouterLinkStub } } })
  await flushPromises()
  expect(page.text()).toContain('Factory could not load the repository list.')
  expect(page.text()).toContain('Detected on the Factory machine: Codex.')
  await page.get('[data-step="connect"] button').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('codex 0.123.0 started successfully.')
  expect(page.find('input').exists()).toBe(false)
  available = true
  await page.get('[data-step="track"] button').trigger('click')
  await flushPromises()
  expect(page.get('[data-step="track"]').text()).toContain('shop')
  expect(page.get('[data-step="file"] button').attributes('disabled')).toBeUndefined()
  page.unmount()
})

test('first run leads with Git providers and keeps local tracking behind an explicit disclosure', async () => {
  const requests = stubFetch((url) => {
    if (url === '/api/repositories') return answer([])
    if (url === '/api/harnesses') return answer({ claude: false, codex: false })
    return answer({ connections: [] })
  })
  const page = mount(FirstRun, { global: { stubs: { RouterLink: RouterLinkStub } } })
  try {
    await flushPromises()
    const track = page.get('[data-step="track"]')
    expect(track.findAll('a').map((link) => link.attributes('href'))).toEqual([
      '/git-providers',
      '/repositories',
    ])
    const local = track.get('button')
    expect(local.text()).toBe('Use an existing local checkout')
    expect(local.attributes('aria-expanded')).toBe('false')
    expect(track.find('input').exists()).toBe(false)
    await local.trigger('click')
    await flushPromises()
    expect(local.attributes('aria-expanded')).toBe('true')
    expect(track.get('label').attributes('for')).toBe(track.get('input').attributes('id'))
    expect(requests.some((r) => r.method === 'POST')).toBe(false)
  } finally {
    page.unmount()
  }
})
