import '../../support/select-fields'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test } from 'vitest'
import { answer, stubFetch } from '../../support/board'
import { INLINE, named } from '../../support/overlay'
import { clear, notice } from '@/lib/notice'
import CustomMcp from '@/components/CustomMcp.vue'
import { base } from '@/components/mcpConfig'

enableAutoUnmount(afterEach)
afterEach(clear)
const server = {
  name: 'Docs',
  id: 'docs',
  enabled: false,
  timeout_seconds: 25,
  credential: 'MCP_DOCS',
  url: 'https://docs.example/mcp',
}
function list() {
  return mount(CustomMcp, {
    attachTo: document.body,
    global: { stubs: { Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
}

test('server list shows loading and a retry before it can show a real empty state', async () => {
  let reads = 0
  stubFetch(() => (++reads === 1 ? answer({ detail: 'Cannot load servers' }, 503) : answer([])))
  const view = list()
  expect(view.get('[aria-live="polite"]').text()).toContain('Reading MCP servers')
  expect(view.get('[aria-busy="true"]').find('[data-read-shape]').exists()).toBe(true)
  await flushPromises()
  expect(view.text()).toContain('Cannot load servers')
  expect(view.text()).not.toContain('No custom servers')
  expect(view.text()).not.toContain('Add server')
  await named(view, 'Read again').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('No custom servers')
  expect(named(view, 'Add server').attributes('aria-haspopup')).toBe('dialog')
})

test('add uses a single draft on refusal, supports a preset and starts no discovery when disabled', async () => {
  let posts = 0
  const calls = stubFetch((url, init) => {
    if (url !== base) throw new Error('Unexpected ' + url)
    if (init?.method !== 'POST') return answer([])
    return ++posts === 1 ? answer({ detail: 'Name taken' }, 409) : answer(server)
  })
  const view = list()
  await flushPromises()
  await named(view, 'Add server').trigger('click')
  const dialog = view.get('[role="dialog"][aria-label="Add MCP server"]')
  await dialog.get('#mcp-preset').setValue('Microsoft Learn')
  expect(dialog.get<HTMLInputElement>('#server-url').element.value).toBe(
    'https://learn.microsoft.com/api/mcp',
  )
  await dialog.get('#mcp-preset').setValue('')
  expect(dialog.get<HTMLInputElement>('#server-url').element.value).toBe('')
  await dialog.get('#server-url').setValue(server.url)
  await dialog.get('#mcp-name').setValue('Taken')
  await dialog.get('#mcp-enabled').trigger('click')
  await dialog.trigger('submit')
  await flushPromises()
  expect(dialog.get('[role="alert"]').text()).toContain('Name taken')
  expect(dialog.get<HTMLInputElement>('#server-url').element.value).toBe(server.url)
  await dialog.get('#mcp-name').setValue('Docs')
  await dialog.trigger('submit')
  await flushPromises()
  expect(view.find('[role="dialog"]').exists()).toBe(false)
  expect(view.get('article').text()).toContain('Docs')
  expect(calls.map((c) => c.method)).toEqual(['GET', 'POST', 'POST'])
  expect(calls.at(-1)?.body).toEqual({
    name: 'Docs',
    url: server.url,
    enabled: false,
    timeout_seconds: 25,
  })
})

test('server edits preserve the destination, show refusals at the draft and unlock after retry', async () => {
  let writes = 0
  const calls = stubFetch((url) =>
    url === base
      ? answer([server])
      : ++writes === 1
        ? answer({ detail: 'Try another name' }, 409)
        : answer({ ...server, name: 'Guide', timeout_seconds: 12 }),
  )
  const view = list()
  await flushPromises()
  await named(view, 'Edit Docs').trigger('click')
  const dialog = view.get('[role="dialog"][aria-label="Edit Docs"]')
  expect(dialog.text()).toContain(server.url)
  expect(dialog.find('#server-url').exists()).toBe(false)
  await dialog.get('#label-docs').setValue('Guide')
  await dialog.get('#timeout-docs').setValue('12')
  await dialog.trigger('submit')
  await flushPromises()
  expect(dialog.get('[role="alert"]').text()).toContain('Try another name')
  expect(dialog.get<HTMLInputElement>('#label-docs').element.value).toBe('Guide')
  await dialog.trigger('submit')
  await flushPromises()
  expect(view.find('[role="dialog"]').exists()).toBe(false)
  expect(view.get('article').text()).toContain('Guide')
  expect(calls.at(-1)?.body).toEqual({ name: 'Guide', timeout_seconds: 12, enabled: false })
  expect(calls.at(-1)?.url).toBe(base + '/docs/settings')
})

test('a single pending add survives Back and routes a late refusal to the page', async () => {
  const pending: ((reply: Response) => void)[] = []
  const calls = stubFetch((_url, init) =>
    init?.method === 'POST'
      ? new Promise<Response>((resolve) => pending.push(resolve))
      : answer([]),
  )
  const view = list()
  await flushPromises()
  await named(view, 'Add server').trigger('click')
  const form = view.get('form')
  await form.get('#mcp-preset').setValue('OpenAI Docs')
  await form.trigger('submit')
  await form.trigger('submit')
  expect(form.attributes('aria-busy')).toBe('true')
  expect(calls).toHaveLength(2)
  await view.getComponent({ name: 'McpEditor' }).vm.$emit('cancel')
  await flushPromises()
  expect(named(view, 'Add server').attributes()).toHaveProperty('disabled')
  for (const done of pending) done(answer({ detail: 'Could not save server' }, 503))
  await flushPromises()
  expect(notice.text).toBe('Could not save server')
  await named(view, 'Add server').trigger('click')
  expect(view.get<HTMLInputElement>('#mcp-name').element.value).toBe('')
  expect(view.get('form').text()).not.toContain('Could not save server')
})

test('cancelling an add discards the draft and a failed tool inspection retries only that server', async () => {
  let attempts = 0
  const calls = stubFetch((url) => {
    if (url === base) return answer([{ ...server, enabled: true }])
    if (url === base + '/docs/tools')
      return ++attempts === 1 ? answer({ detail: 'Server unavailable' }, 503) : answer([])
    if (url === base + '/docs/controls')
      return answer({ rules: {}, usage: { calls: 0, failures: 0, elapsed_ms: 0, characters: 0 } })
    throw new Error('Unexpected request')
  })
  const view = list()
  await flushPromises()
  await named(view, 'Add server').trigger('click')
  await view.get('#mcp-name').setValue('discarded')
  await named(view, 'Cancel').trigger('click')
  await flushPromises()
  expect(view.find('[role="dialog"]').exists()).toBe(false)
  expect(calls.every((call) => call.method === 'GET')).toBe(true)
  await named(view, 'Inspect tools').trigger('click')
  await flushPromises()
  expect(view.get('article').text()).toContain('Server unavailable')
  await named(view, 'Inspect tools').trigger('click')
  await flushPromises()
  expect(view.get('article').text()).toContain('No tools advertised')
  expect(view.get('article').text()).not.toContain('Server unavailable')
  expect(attempts).toBe(2)
})
