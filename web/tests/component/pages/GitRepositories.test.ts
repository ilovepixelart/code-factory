import { chooseManaged } from '../../support/managed'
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

test('the provider shortcut is consumed once and only reads the chosen catalog', async () => {
  const sent = stubFetch((url) => answer(url === '/api/git-providers' ? providers : []))
  history.replaceState({ addFromProvider: '2', position: 17 }, '')
  const page = mount(ManagedRepository, { global, attachTo: document.body })
  await flushPromises()
  expect(isOpen(page)).toBe(true)
  expect(page.get('#managed-provider').text()).toContain('GitLab')
  expect(sent.map((r) => r.url)).toEqual([
    '/api/git-providers',
    '/api/git-providers/2/repositories',
  ])
  expect(named(page, 'Clone and add').element.disabled).toBe(true)
  await named(page, 'Cancel').trigger('click')
  await flushPromises()
  expect(history.state).toMatchObject({ addFromProvider: null, position: 17 })
  await named(page, 'Add repository').trigger('click')
  await flushPromises()
  expect(page.get('#managed-provider').text()).toContain('Choose provider')
  expect(sent.filter((r) => r.url.endsWith('/repositories'))).toHaveLength(1)
  page.unmount()
})

test('a stale shortcut cannot fetch an unlisted provider or clone from its cached catalog', async () => {
  const sent = stubFetch(() => answer(providers))
  history.replaceState({ addFromProvider: 'gone' }, '')
  testQueryClient().setQueryData(['provider-repositories', 'gone'], ['https://example.org/a/b'])
  const page = mount(ManagedRepository, { global, attachTo: document.body })
  await flushPromises()
  expect(page.text()).toContain('no longer available')
  expect(named(page, 'Clone and add').element.disabled).toBe(true)
  await page.get('form').trigger('submit')
  expect(sent.map((r) => r.url)).toEqual(['/api/git-providers'])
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
  const page = await openClone()
  await flushPromises()
  expect(sent).toHaveLength(1)
  await chooseManaged(page, '#managed-provider', '1')
  await flushPromises()
  await chooseManaged(page, '#managed-origin', github)
  testQueryClient().setQueryData(['provider-repositories', '1'], [github + '-renamed'])
  await flushPromises()
  expect(page.get('#managed-origin').attributes('data-value')).toBe('')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  expect(page.text()).toContain('no longer available')
  await chooseManaged(page, '#managed-origin', github + '-renamed')
  await chooseManaged(page, '#managed-provider', '3')
  await flushPromises()
  expect(page.get('#managed-origin').attributes('data-value')).toBe('')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  await chooseManaged(page, '#managed-origin', azure)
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
test('large catalogs let you browse a window of results and search beyond it', async ({
  onTestFinished,
}) => {
  // happy-dom has no layout. The virtualizer reads the viewport and mounted row heights.
  const viewport = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(240)
  const row = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(32)
  onTestFinished(() => {
    viewport.mockRestore()
    row.mockRestore()
  })
  const urls = Array.from(
    { length: 500 },
    (_, i) => 'https://github.com/northwind/catalog-' + String(i),
  )
  const sent = stubFetch((url) => answer(url === '/api/git-providers' ? providers : urls))
  const page = await openClone()
  await chooseManaged(page, '#managed-provider', '1')
  await page.get('#managed-origin').trigger('keydown', { key: 'ArrowDown' })
  await flushPromises()
  const item = '[data-slot="combobox-item"]'
  expect(page.get(item).text()).toBe('northwind/catalog-0')
  expect(page.get(item).attributes('aria-setsize')).toBe('500')
  expect(page.findAll(item).length).toBeLessThan(50)
  expect(page.text()).not.toContain('northwind/catalog-499')
  await page.get(item).trigger('click')
  await flushPromises()
  expect(page.get('#managed-origin').attributes('data-value')).toBe(urls[0])
  await page.get('#managed-origin').trigger('click')
  await flushPromises()
  expect(page.get(item).attributes('aria-selected')).toBe('true')
  expect(page.get(item).find('[data-slot="combobox-item-indicator"]').exists()).toBe(true)
  await page.get('[aria-label="Search repositories"]').setValue('CATALOG-499')
  await flushPromises()
  expect(page.findAll(item)).toHaveLength(1)
  await page.get(item).trigger('click')
  await flushPromises()
  expect(page.get('#managed-origin').attributes('data-value')).toBe(urls.at(-1))
  expect(sent.some((request) => request.method === 'POST')).toBe(false)
  page.unmount()
})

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
  expect(page.text()).toContain('Reopen Settings')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.find((r) => r.method === 'POST')?.body).toEqual({
    revision: 4,
    config: config.replace('before', 'after'),
    allow_override: true,
  })
  page.unmount()
})

test('the editor explains which file values take precedence while preserving database values', async () => {
  stubFetch((url) =>
    answer(
      url === '/api/project-options'
        ? [field]
        : {
            revision: 2,
            origin: null,
            config: '[checks]\ncommand = "saved"',
            allow_override: true,
            override_keys: ['checks.command'],
            problem: '',
          },
    ),
  )
  const page = mount(RepositorySettings, { global, attachTo: document.body })
  page.vm.show(new MouseEvent('click'), 'api')
  await flushPromises()
  expect(page.text()).toContain('File takes priority for checks.command')
  expect(page.text()).toContain('TOML override')
  await page.get('[role=checkbox]').trigger('click')
  expect(page.text()).not.toContain('File takes priority')
  expect((page.get('input[type=text]').element as HTMLInputElement).value).toBe('saved')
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
  await chooseManaged(page, '#managed-provider', '1')
  await chooseManaged(page, '#managed-origin', 'https://github.com/northwind/repo0')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.text()).toContain('Clone failed')
  expect(page.get('#managed-origin').attributes('data-value')).toBe(urls[0])
  await page.get('#managed-origin').trigger('click')
  await flushPromises()
  const search = page.get('[aria-label="Search repositories"]')
  expect((search.element as HTMLInputElement).value).toBe('')
  await search.setValue('absent')
  await flushPromises()
  expect(page.text()).toContain('Try a different repository name')
  expect(page.get('#managed-origin').attributes('data-value')).toBe('')
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  testQueryClient().setQueryData(
    ['provider-repositories', '1'],
    ['https://github.com/northwind/app%20one'],
  )
  await flushPromises()
  await search.setValue(' APP ONE ')
  await flushPromises()
  expect(page.get('[data-slot="combobox-item"]').text()).toBe('northwind/app one')
  await page.get('[data-slot="combobox-item"]').trigger('click')
  await flushPromises()
  expect(page.get('#managed-origin').attributes('data-value')).toBe(
    'https://github.com/northwind/app%20one',
  )
  expect(page.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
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
