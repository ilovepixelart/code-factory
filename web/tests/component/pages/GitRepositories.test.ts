import { flushPromises, mount } from '@vue/test-utils'
import { test, expect, afterEach, vi } from 'vitest'
import { INLINE, isOpen, named } from '../../support/overlay'
import { testQueryClient } from '../../support/unstubbed-fetch'
import { answer, stubFetch } from '../../support/board'
import ManagedRepository from '@/components/ManagedRepository.vue'
import RepositorySettings from '@/components/RepositorySettings.vue'
import { readFields, writeField } from '@/lib/repositoryFields'

const providers = ['github', 'gitlab', 'azure'].map((host, index) => ({
  id: String(index + 1),
  namespace: 'northwind',
  host,
  token_set: true,
}))
const global = {
  stubs: { RouterLink: true, Teleport: { ...INLINE.Teleport, inheritAttrs: false } },
}

async function openClone() {
  const page = mount(ManagedRepository, { global, attachTo: document.body })
  await flushPromises()
  expect(page.find('form').exists()).toBe(false)
  await named(page, 'Add repository').trigger('click')
  await flushPromises()
  expect(isOpen(page)).toBe(true)
  return page
}
afterEach(() => {
  vi.unstubAllGlobals()
})

test('provider selection resets repository and submits only the selected link', async () => {
  const github = 'https://github.com/northwind/shop'
  const azure = 'https://dev.azure.com/northwind/shop/_git/api'
  const sent = stubFetch((url) => {
    if (url === '/api/git-providers') return answer(providers)
    if (url === '/api/projects') return answer({ name: 'api' })
    return answer([url.endsWith('/1/repositories') ? github : azure])
  })
  const page = await openClone()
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
  testQueryClient().setQueryData(['provider-repositories', '1'], [github + '-renamed'])
  await flushPromises()
  expect(page.get('#managed-origin').attributes('data-value')).toBe('')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  expect(page.text()).toContain('no longer available')
  await choose('#managed-origin', github + '-renamed')
  await choose('#managed-provider', '3')
  await flushPromises()
  expect(page.get('#managed-origin').attributes('data-value')).toBe('')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  await choose('#managed-origin', azure)
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.find((r) => r.method === 'POST')?.body).toEqual({ provider: '3', origin: azure })
  expect(page.emitted('created')).toEqual([['api']])
  expect(isOpen(page)).toBe(false)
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
  const page = mount(RepositorySettings, {
    global,
    attachTo: document.body,
  })
  page.vm.show(new MouseEvent('click'), 'api')
  await flushPromises()
  expect(isOpen(page)).toBe(true)
  expect(page.get('[data-settings-fields]').classes()).not.toContain('overflow-auto')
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

test('clone errors keep the selection for retry and filtering resets it', async () => {
  const urls = Array.from({ length: 14 }, (_, i) => 'https://github.com/northwind/repo' + String(i))
  stubFetch((url) =>
    url === '/api/projects'
      ? answer({ detail: 'Clone failed' }, 503)
      : answer(url === '/api/git-providers' ? providers : urls),
  )
  const page = await openClone()
  await flushPromises()
  for (const id of ['#managed-provider', '#managed-origin']) {
    await page.get(id).trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const value = id === '#managed-provider' ? '1' : 'https://github.com/northwind/repo0'
    const option = document.querySelector<HTMLElement>(`[role="option"][data-value="${value}"]`)
    expect(option).toBeTruthy()
    option?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await flushPromises()
  }
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.text()).toContain('Clone failed')
  expect(page.get('#managed-origin').attributes('data-value')).toBe(urls[0])
  await page.get('input[type=search]').setValue('absent')
  expect(page.text()).toContain('Try a different repository name')
  expect(page.get('#managed-origin').attributes('data-value')).toBe('')
  page.unmount()
})

test('edit flags and repeated settings, then recover from a stale revision', async () => {
  const options = [
    { ...field, key: 'enabled', kind: 'true or false' },
    { ...field, section: 'jobs', repeated: true },
  ]
  stubFetch((url, init) =>
    init?.method === 'POST'
      ? answer({ detail: 'Stale revision' }, 409)
      : answer(
          url === '/api/project-options'
            ? options
            : {
                revision: 2,
                config: '',
                override_keys: ['checks.enabled'],
                problem: 'Bad override',
                allow_override: true,
              },
        ),
  )
  const page = mount(RepositorySettings, {
    global,
    attachTo: document.body,
  })
  async function click(label: string) {
    const b = page.findAll('button').find((item) => item.text() === label)
    expect(b, label).toBeDefined()
    await b?.trigger('click')
    await flushPromises()
  }
  page.vm.show(new MouseEvent('click'), 'api')
  await flushPromises()
  expect(page.text()).toContain('Bad override')
  await page.get('[id$="0enabled"]').trigger('keydown', { key: 'Enter' })
  await flushPromises()
  document
    .querySelector('[role=option][data-value=true]')
    ?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
  await flushPromises()
  await click('Edit TOML')
  expect(page.get('textarea').element.value).toContain('enabled = true')
  await page.get('textarea').setValue('[checks]\nenabled = false')
  await click('Use form')
  const search = page.get('input[type=search]')
  await search.setValue('absent')
  expect(page.text()).toContain('Try another option')
  await search.setValue('jobs')
  await click('Add entry')
  expect(page.text()).toContain('Entry 1')
  await click('Remove entry')
  expect(page.text()).not.toContain('Entry 1')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.text()).toContain('Stale revision')
  await click('Reload saved settings')
  expect(page.text()).not.toContain('Stale revision')
  await named(page, 'Cancel').trigger('click')
  await flushPromises()
  expect(isOpen(page)).toBe(false)
  expect(page.find('form').exists()).toBe(false)
  page.unmount()
})

test('form edits preserve comments and reject unsupported string escapes', () => {
  const text = "[checks]\ncommand = 'one' # keep"
  const block = readFields(text, [field])?.[0]
  expect(writeField(text, field, block, '')).toBe('[checks]\n# keep')
  expect(writeField('', field, undefined, '')).toBe('')
  expect(writeField('[checks]', field, readFields('[checks]', [field])?.[0], 'two')).toContain(
    'command = "two"',
  )
  expect(readFields('[checks]\ncommand = "\\q"', [field])).toBeNull()
  expect(writeField('', { ...field, example: '[]' }, undefined, '[]')).toContain('command = []')
  expect(writeField('', { ...field, example: '10' }, undefined, '8')).toContain('command = 8')
})
