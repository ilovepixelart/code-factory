import { INLINE } from '../../support/overlay'
import { mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import WorkspaceSwitcher from '@/components/WorkspaceSwitcher.vue'
import McpEditor from '@/components/McpEditor.vue'
import { parseConfig } from '@/components/mcpConfig'

test('workspace links stay on loopback and drop the current repository and query', () => {
  const meta = document.createElement('meta')
  meta.name = 'factory-workspace'
  document.head.append(meta)
  try {
    vi.stubGlobal('location', new URL('http://127.0.0.1:4000/tickets?repository=example'))
    for (const content of ['private:4000', 'private:65536', 'unknown:4001', '']) {
      meta.content = content
      const wrapper = mount(WorkspaceSwitcher)
      expect(wrapper.find('nav').exists()).toBe(false)
      wrapper.unmount()
    }
    meta.content = 'private:4001'
    const wrapper = mount(WorkspaceSwitcher)
    expect(wrapper.get('[aria-current]').text()).toBe('Private')
    expect(wrapper.get('a').attributes('href')).toBe('http://127.0.0.1:4001/')
    wrapper.unmount()
  } finally {
    meta.remove()
    vi.unstubAllGlobals()
  }
})

test('local stdio settings round trip through JSON without running a tool', async () => {
  const wrapper = mount(McpEditor, {
    attachTo: document.body,
    global: { stubs: { Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
    props: { busy: false },
  })
  async function select(name: string) {
    const item = wrapper.findAll('button').find((b) => b.text() === name)
    if (!item) throw new Error('Missing ' + name)
    await item.trigger('click')
  }
  await select('Docker stdio')
  const image = 'sha256:' + 'a'.repeat(64)
  await wrapper.get('#mcp-name').setValue('Local')
  await wrapper.get('#server-url').setValue(image)
  await wrapper.get('#mcp-timeout').setValue('32')
  await wrapper.get('#mcp-enabled').trigger('click')
  await select('JSON')
  await select('Docker stdio')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.emitted('save')).toEqual([
    [{ name: 'Local', url: 'docker://' + image, timeout_seconds: 32, enabled: false }],
  ])
  await select('JSON')
  await wrapper.get('#mcp-json').setValue('{')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.text()).toContain('Enter valid JSON')
  await select('HTTPS')
  expect((wrapper.get('#server-url').element as HTMLInputElement).value).toBe('')
  wrapper.unmount()
})

test('reject malformed server names, endpoints and timeouts', () => {
  const valid = { name: 'Docs', url: 'https://example.org/mcp' }
  for (const input of [
    null,
    {},
    { name: 'Docs' },
    { ...valid, url: 'http://example.org' },
    { ...valid, timeout_seconds: 121 },
  ]) {
    expect(() => parseConfig(JSON.stringify(input))).toThrow()
  }
})
