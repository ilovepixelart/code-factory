import { flushPromises, mount } from '@vue/test-utils'
import { test, expect, afterEach, vi } from 'vitest'
import { answer, stubFetch } from '../../support/board'
import GitProviders from '@/pages/GitProvidersPage.vue'
import ManagedProject from '@/components/ManagedProject.vue'
import ProjectSettings from '@/components/ProjectSettings.vue'
import { readFields, writeField } from '@/lib/projectFields'

const providers = ['github', 'gitlab', 'azure'].map((host, index) => ({
  id: String(index + 1),
  namespace: 'northwind',
  host,
  token_set: true,
}))
const global = { stubs: { RouterLink: true } }
afterEach(() => {
  vi.unstubAllGlobals()
})

test('a pasted Azure token is write-only and cleared immediately', async () => {
  const sent = stubFetch((_url, init) => answer(init?.method === 'POST' ? providers[2] : providers))
  const page = mount(GitProviders, { global })
  await flushPromises()
  await page.get('#git-host-azure').trigger('click')
  await page.get('#git-namespace').setValue('northwind')
  const input = page.get<HTMLInputElement>('#git-pat')
  expect(input.attributes('type')).toBe('password')
  await input.setValue('fixture-only')
  await page.get('form').trigger('submit')
  expect(input.element.value).toBe('')
  await flushPromises()
  expect(page.html()).not.toContain('fixture-only')
  expect(sent.find((r) => r.method === 'POST')).toMatchObject({
    url: '/api/git-providers',
    body: { host: 'azure', namespace: 'northwind', token: 'fixture-only' },
  })
  page.unmount()
})

test('provider selection resets repository and submits only the selected link', async () => {
  const github = 'https://github.com/northwind/shop'
  const azure = 'https://dev.azure.com/northwind/shop/_git/api'
  const sent = stubFetch((url) => {
    if (url === '/api/git-providers') return answer(providers)
    if (url === '/api/projects') return answer({ name: 'api' })
    return answer([url.endsWith('/1/repositories') ? github : azure])
  })
  const page = mount(ManagedProject, { global })
  await flushPromises()
  async function choose(id: string, value: string) {
    await page.get(id).trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const option = document.querySelector<HTMLElement>(`[role="option"][data-value="${value}"]`)
    expect(option).toBeTruthy()
    option?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await flushPromises()
  }
  expect(sent).toHaveLength(1)
  await choose('#managed-provider', '1')
  await flushPromises()
  await choose('#managed-origin', github)
  await choose('#managed-provider', '3')
  await flushPromises()
  expect(page.get('#managed-origin').attributes('data-value')).toBe('')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  await choose('#managed-origin', azure)
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.find((r) => r.method === 'POST')?.body).toEqual({ provider: '3', origin: azure })
  expect(page.emitted('created')).toEqual([['api']])
  page.unmount()
})

const field = {
  section: 'checks',
  group: '',
  key: 'command',
  description: 'Run tests.',
  example: '"pytest"',
  kind: 'text, not empty',
  repeated: false,
}
test('settings keep comments and opt in to TOML overrides', async () => {
  const config = '# keep\n[checks]\ncommand = "before" # local note'
  const sent = stubFetch((url) =>
    answer(
      url === '/api/project-options'
        ? [field]
        : {
            origin: null,
            revision: 4,
            config,
            allow_override: false,
            override_keys: [],
            problem: '',
          },
    ),
  )
  const page = mount(ProjectSettings, { props: { name: 'api' } })
  await page.get('button').trigger('click')
  await flushPromises()
  await page.get('input[type=text]').setValue('after')
  await page.get('[role=checkbox]').trigger('click')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.find((r) => r.method === 'POST')?.body).toEqual({
    revision: 4,
    config: config.replace('before', 'after'),
    allow_override: true,
  })
  page.unmount()
})

test('repeated entries target only their own block and multiline input uses full editor', () => {
  const item = { ...field, section: 'automations', key: 'name', repeated: true }
  const text = '[[automations]]\nname = "a"\n[[automations]]\nname = "b"'
  expect(writeField(text, item, readFields(text, [item])?.[1], 'c')).toBe(
    text.replace('"b"', '"c"'),
  )
  expect(readFields('[checks]\ncommand = """hello\nworld"""', [field])).toBeNull()
})
