import { flushPromises, mount, enableAutoUnmount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import { answer, memoryRouter, stubFetch } from '../../support/board'
import TicketShortcut from '@/pages/TicketShortcut.vue'
import { router } from '@/router'

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())

async function open() {
  const local = memoryRouter([...router.options.routes])
  await local.push('/tickets/CF-1?tab=review#changes')
  const view = mount(TicketShortcut, { global: { plugins: [local] } })
  await flushPromises()
  return { local, view }
}

test('short link selects the registered checkout and preserves query and fragment', async () => {
  const sent = stubFetch(() => answer({ repository: 'front end' }))
  const { local } = await open()
  await vi.waitFor(() => {
    expect(local.currentRoute.value.fullPath).toBe('/tickets/front%20end/CF-1?tab=review#changes')
  })
  expect(sent.map((request) => request.url)).toEqual(['/api/tickets/CF-1'])
})

test('unknown global id renders the missing page', async () => {
  stubFetch(() => answer({ detail: 'Missing' }, 404))
  const { view } = await open()
  await vi.waitFor(() => {
    expect(view.text()).toContain('Nothing at this address')
  })
})

test('an unavailable board offers a retry', async () => {
  let attempts = 0
  stubFetch(() => (++attempts === 1 ? answer({}, 503) : answer({ repository: 'sample' })))
  const { view, local } = await open()
  await vi.waitFor(() => {
    expect(view.text()).toContain('Retry')
  })
  await view.get('button').trigger('click')
  await vi.waitFor(() => {
    expect(local.currentRoute.value.path).toBe('/tickets/sample/CF-1')
  })
})
