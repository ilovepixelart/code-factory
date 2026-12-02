import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import FirstRun from '@/components/FirstRun.vue'
import { answer, stubFetch } from '../../support/board'

afterEach(() => vi.unstubAllGlobals())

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
