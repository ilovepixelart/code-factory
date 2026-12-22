import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { test, expect, afterEach, vi } from 'vitest'
import { INLINE, escape, isOpen, named } from '../../support/overlay'
import { testQueryClient } from '../../support/unstubbed-fetch'
import { answer, stubFetch } from '../../support/board'
import GitProviders from '@/pages/GitProvidersPage.vue'

const providers = ['github', 'gitlab', 'azure'].map((host, index) => ({
  id: String(index + 1),
  namespace: 'northwind',
  host,
  token_set: true,
  revision: 'a'.repeat(64),
  repository_count: 0,
}))
const providerGlobal = {
  stubs: { RouterLink: RouterLinkStub, Teleport: { ...INLINE.Teleport, inheritAttrs: false } },
}
afterEach(() => {
  vi.unstubAllGlobals()
})

test('add is a separate dialog that discards secrets on switch and cancel', async () => {
  const sent = stubFetch(() => answer(providers))
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  expect(isOpen(page)).toBe(false)
  expect(page.find('form').exists()).toBe(false)
  expect(page.findAll('[role="listitem"]')).toHaveLength(3)
  await named(page, 'Add provider').trigger('click')
  await flushPromises()
  expect(isOpen(page)).toBe(true)
  const secret = page.get<HTMLInputElement>('#git-pat')
  await secret.setValue('fixture-secret')
  await page.get('#git-host-gitlab').trigger('click')
  expect(secret.element.value).toBe('')
  expect(page.get('#git-namespace-label').text()).toBe('Group or subgroup path')
  await page.get('#git-namespace').setValue('northwind/subgroup')
  await secret.setValue('another-fixture')
  await named(page, 'Cancel').trigger('click')
  expect(secret.element.value).toBe('')
  await flushPromises()
  expect(isOpen(page)).toBe(false)
  await named(page, 'Add provider').trigger('click')
  await flushPromises()
  expect(page.get<HTMLInputElement>('#git-namespace').element.value).toBe('')
  expect(page.get<HTMLInputElement>('#git-pat').element.value).toBe('')
  expect(page.get('#git-host-github').attributes('aria-pressed')).toBe('true')
  expect(sent.filter((r) => r.method === 'POST')).toHaveLength(0)
  page.unmount()
})

test('editing a provider keeps its identity, clears stale choices and closes on success', async () => {
  const key = ['provider-repositories', '1']
  const old = { ...providers[0], token_set: false }
  const sent = stubFetch((_url, init) => answer(init?.method === 'POST' ? providers[0] : [old]))
  testQueryClient().setQueryData(key, ['stale'])
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  expect(page.text()).toContain('Public access')
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  expect(page.get('[role="dialog"]').text()).toContain('Edit provider')
  expect(page.get<HTMLInputElement>('#git-namespace').element.value).toBe('northwind')
  expect(page.get('#git-host-github').attributes('aria-pressed')).toBe('true')
  expect(named(page, 'Verify and save').element.disabled).toBe(true)
  expect(page.get<HTMLInputElement>('#git-pat').element.required).toBe(false)
  expect(page.get('#git-token-help').text()).toContain('public')
  await page.get('form').trigger('submit')
  expect(sent.filter((r) => r.method === 'POST')).toHaveLength(0)
  await page.get('#git-pat').setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.filter((r) => r.method === 'POST').map((r) => r.body)).toEqual([
    {
      host: 'github',
      namespace: 'northwind',
      token: 'fixture-only',
      replace_id: '1',
      revision: 'a'.repeat(64),
    },
  ])
  expect(testQueryClient().getQueryData(key)).toBeUndefined()
  expect(isOpen(page)).toBe(false)
  expect(page.text()).toContain('northwind saved.')
  const links = page.findAllComponents(RouterLinkStub)
  expect(links.map((link) => link.props('to'))).toEqual([
    '/repositories',
    { path: '/repositories', state: { addFromProvider: '1' } },
    { path: '/repositories', state: { addFromProvider: '1' } },
  ])
  expect(links.at(-1)?.text()).toBe('Choose a repository')
  page.unmount()
})

test('a rejected secret stays hidden and public access takes an explicit choice', async () => {
  const attempts = [answer({ detail: 'no fixture-only allowed' }, 409), answer(providers[0])]
  const sent = stubFetch((_url, init) =>
    init?.method === 'POST' ? (attempts.shift() ?? answer({}, 500)) : answer([]),
  )
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await named(page, 'Add provider').trigger('click')
  await flushPromises()
  await page.get('#git-namespace').setValue(' northwind ')
  await page.get('#git-pat').setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.html()).not.toContain('fixture-only')
  expect(page.get('[role="alert"]').text()).toContain('Unable to save')
  expect(page.get<HTMLInputElement>('#git-pat').element.value).toBe('')
  await page.get('form').trigger('submit')
  expect(sent.filter((r) => r.method === 'POST')).toHaveLength(1)
  await named(page, 'Use public access instead').trigger('click')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.filter((r) => r.method === 'POST').at(-1)?.body).toEqual({
    host: 'github',
    namespace: 'northwind',
    token: null,
  })
  expect(isOpen(page)).toBe(false)
  page.unmount()
})

test('the provider list can retry without showing false onboarding', async () => {
  let calls = 0
  stubFetch(() => (++calls === 1 ? answer({}, 503) : answer(providers)))
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  expect(page.text()).toContain('Unable to load providers.')
  expect(page.text()).not.toContain('No Git providers yet')
  await named(page, 'Read again').trigger('click')
  await flushPromises()
  expect(page.findAll('[role="listitem"]')).toHaveLength(3)
  page.unmount()
})

test('a pasted Azure token is write-only and cleared immediately', async () => {
  const sent = stubFetch((_url, init) => answer(init?.method === 'POST' ? providers[2] : providers))
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await named(page, 'Add provider').trigger('click')
  await flushPromises()
  await page.get('#git-host-azure').trigger('click')
  expect(page.findAll('[data-provider-selected]')).toHaveLength(1)
  expect(page.get('#git-host-azure').attributes('aria-pressed')).toBe('true')
  expect(page.get('#git-host-azure').find('[data-provider-selected]').exists()).toBe(true)
  expect(page.get('#git-host-github').attributes('aria-pressed')).toBe('false')
  expect(page.get('#git-host-azure').classes()).toContain('text-foreground')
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

test('rotating a token clears failed input and allows cancellation', async () => {
  stubFetch((_url, init) =>
    init?.method === 'POST' ? answer({ detail: 'Provider refused' }, 409) : answer(providers),
  )
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  const token = page.get<HTMLInputElement>('#git-pat')
  await token.setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.text()).toContain('Provider refused')
  expect(token.element.value).toBe('')
  await named(page, 'Cancel').trigger('click')
  expect(isOpen(page)).toBe(false)
  expect(page.text()).not.toContain('Provider refused')
  page.unmount()
})

test('an empty provider list points to onboarding', async () => {
  stubFetch(() => answer([]))
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  expect(page.text()).toContain('No Git providers yet')
  page.unmount()
})

function heldResponse() {
  let resolve: (answer: Response) => void = () => undefined
  const promise = new Promise<Response>((done) => (resolve = done))
  return { promise, resolve }
}

test('the last provider list survives a delayed and then failed read after a save', async () => {
  const waiting = heldResponse()
  const prior = { ...providers[0], token_set: false }
  let reads = 0
  const sent = stubFetch((_url, init) => {
    if (init?.method === 'POST') return answer({ ...providers[0], token: 'fixture-only' })
    reads++
    if (reads === 1) return answer([prior, providers[1]])
    return reads === 2 ? waiting.promise : answer(providers)
  })
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  const first = () => page.get('[role="listitem"]')
  const edit = () => first().get('button')
  await edit().trigger('click')
  await flushPromises()
  await page.get('#git-pat').setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(first().text()).toContain('Personal access token')
  expect(edit().attributes('aria-disabled')).toBe('true')
  expect(edit().attributes('aria-description')).toContain('Refreshing')
  await edit().trigger('click')
  await flushPromises()
  expect(isOpen(page)).toBe(false)
  waiting.resolve(answer({ detail: 'fixture-only' }, 503))
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toContain('Showing the last successful read')
  expect(page.findAll('[role="listitem"]')).toHaveLength(2)
  expect(edit().attributes('aria-description')).toContain('Read again')
  expect(page.html()).not.toContain('fixture-only')
  expect(testQueryClient().getQueryData(['git-providers'])).toEqual(providers.slice(0, 2))
  await named(page, 'Read again').trigger('click')
  await flushPromises()
  expect(page.findAll('[role="listitem"]')).toHaveLength(3)
  expect(edit().attributes('aria-disabled')).toBeUndefined()
  expect(sent.map((r) => r.method)).toEqual(['GET', 'POST', 'GET', 'GET'])
  page.unmount()
})

test('saving the first provider keeps the confirmed row when refreshing an empty list fails', async () => {
  let saved = false
  stubFetch((_url, init) => {
    if (init?.method === 'POST') {
      saved = true
      return answer({ ...providers[0], token_set: false })
    }
    return saved ? answer({}, 503) : answer([])
  })
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await named(page, 'Add provider').trigger('click')
  await flushPromises()
  await page.get('#git-namespace').setValue('northwind')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.text()).not.toContain('No Git providers yet')
  expect(page.get('[role="listitem"]').text()).toContain('Public access')
  expect(page.get('[role="alert"]').text()).toContain('Read again')
  page.unmount()
})

test('a pending verification clears the token immediately and ignores duplicate submissions', async () => {
  const pending = heldResponse()
  const sent = stubFetch((_url, init) =>
    init?.method === 'POST' ? pending.promise : answer(providers),
  )
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  const token = page.get<HTMLInputElement>('#git-pat')
  await token.setValue('test-only')
  const form = page.get('form')
  await form.trigger('submit')
  expect(token.element.value).toBe('')
  expect(form.attributes('aria-busy')).toBe('true')
  expect(named(page, 'Cancel').element.disabled).toBe(true)
  // Browser key presses are cancelable. While the write is pending, Escape should stay put.
  const key = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
  form.element.dispatchEvent(key)
  await flushPromises()
  expect(key.defaultPrevented).toBe(true)
  document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }))
  await flushPromises()
  expect(isOpen(page)).toBe(true)
  await form.trigger('submit')
  expect(sent.filter((r) => r.method === 'POST')).toHaveLength(1)
  pending.resolve(answer(providers[0]))
  await flushPromises()
  expect(isOpen(page)).toBe(false)
  page.unmount()
})

test('saving the first provider wins over an earlier list request', async () => {
  const first = heldResponse()
  let reads = 0
  stubFetch((_url, init) => {
    if (init?.method === 'POST') return answer(providers[0])
    return ++reads === 1 ? first.promise : answer([providers[0]])
  })
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  expect(page.text()).toContain('Reading Git providers')
  await named(page, 'Add provider').trigger('click')
  await flushPromises()
  await page.get('#git-namespace').setValue('northwind')
  await page.get('form').trigger('submit')
  await flushPromises()
  first.resolve(answer([]))
  await flushPromises()
  expect(page.findAll('[role="listitem"]')).toHaveLength(1)
  page.unmount()
})

test('a rejected public lookup keeps the account for correction and Escape resets the dialog', async () => {
  stubFetch((_url, init) =>
    init?.method === 'POST' ? answer({ detail: 'Account unavailable' }, 409) : answer([]),
  )
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await named(page, 'Add provider').trigger('click')
  await flushPromises()
  const account = page.get<HTMLInputElement>('#git-namespace')
  await account.setValue('northwind')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(account.element.value).toBe('northwind')
  expect(document.activeElement).toBe(account.element)
  expect(page.get('[role="alert"]').text()).toBe('Account unavailable')
  expect(page.get<HTMLInputElement>('#git-pat').element.required).toBe(false)
  await escape(page)
  expect(isOpen(page)).toBe(false)
  expect(page.find('[role="alert"]').exists()).toBe(false)
  page.unmount()
})

test('a save rejected after Back stays visible on the list until the next attempt', async () => {
  const pending = heldResponse()
  stubFetch((_url, init) => (init?.method === 'POST' ? pending.promise : answer([providers[0]])))
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  await page.get('#git-pat').setValue('test-only')
  await page.get('form').trigger('submit')
  history.back()
  await new Promise((resolve) => setTimeout(resolve, 0))
  await flushPromises()
  expect(isOpen(page)).toBe(false)
  pending.resolve(answer({ detail: 'Credential store unavailable' }, 503))
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toBe('Credential store unavailable')
  await named(page, 'Add provider').trigger('click')
  await flushPromises()
  expect(page.find('[role="alert"]').exists()).toBe(false)
  page.unmount()
})

test('a same-service correction keeps the saved token and sends only the revision', async () => {
  const provider = providers[0]
  const changed = { ...provider, namespace: 'northstar', revision: 'b'.repeat(64) }
  let saved = false
  const sent = stubFetch((_url, init) => {
    if (init?.method === 'POST') {
      saved = true
      return answer(changed)
    }
    return answer([saved ? changed : provider])
  })
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  const namespace = page.get<HTMLInputElement>('#git-namespace')
  expect(document.activeElement).toBe(namespace.element)
  expect(page.get<HTMLInputElement>('#git-pat').element.required).toBe(false)
  expect(page.get<HTMLInputElement>('#git-pat').element.value).toBe('')
  await namespace.setValue(' northstar ')
  expect(page.get('#git-token-help').text()).toContain('keep the saved token')
  expect(named(page, 'Verify and save').element.disabled).toBe(false)
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.filter((r) => r.method === 'POST').map((r) => r.body)).toEqual([
    {
      host: 'github',
      namespace: 'northstar',
      replace_id: '1',
      revision: provider?.revision,
      token: null,
    },
  ])
  expect(page.get('[role="listitem"]').text()).toContain('northstar')
  expect(page.text()).not.toContain('northwind')
  page.unmount()
})

test('changing the service clears pasted credentials and requires fresh private access', async () => {
  const sent = stubFetch(() => answer(providers))
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  const pat = page.get<HTMLInputElement>('#git-pat')
  await pat.setValue('fixture-only')
  await page.get('#git-host-gitlab').trigger('click')
  expect(pat.element.value).toBe('')
  expect(pat.element.required).toBe(true)
  expect(page.get('#git-token-help').text()).toContain('new token')
  const name = page.get<HTMLInputElement>('#git-namespace')
  expect(name.element.value).toBe('')
  await name.setValue('org/subgroup')
  await page.get('form').trigger('submit')
  expect(page.text()).toContain('Enter a personal access token.')
  expect(sent.filter((r) => r.method === 'POST')).toEqual([])
  await page.get('#git-host-github').trigger('click')
  expect(name.element.value).toBe('northwind')
  await named(page, 'Cancel').trigger('click')
  expect(page.get('[role="listitem"]').text()).toContain('northwind')
  page.unmount()
})

test('a linked account explains the lock and only accepts token rotation', async () => {
  const linked = { ...providers[2], repository_count: 2 }
  const sent = stubFetch((_url, init) => answer(init?.method === 'POST' ? linked : [linked]))
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  expect(page.text()).toContain('2 linked repositories')
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  const dialog = page.get('[role="dialog"]')
  expect(dialog.text()).toContain('2 linked repositories')
  expect(dialog.text()).toContain('Add provider')
  expect(dialog.find('#git-namespace').exists()).toBe(false)
  expect(dialog.find('#git-host-github').exists()).toBe(false)
  const input = page.get<HTMLInputElement>('#git-pat')
  expect(document.activeElement).toBe(input.element)
  await input.setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.find((r) => r.method === 'POST')?.body).toEqual({
    host: 'azure',
    namespace: 'northwind',
    token: 'fixture-only',
    replace_id: '3',
    revision: linked.revision,
  })
  page.unmount()
})

test('a stale account reloads behind the dialog without replacing a draft or resubmitting', async () => {
  const latest = { ...providers[0], namespace: 'latest', revision: 'c'.repeat(64) }
  let reads = 0
  const sent = stubFetch((_url, init) => {
    if (init?.method === 'POST') return answer({ detail: 'Reopen the editor.' }, 409)
    return answer([++reads === 1 ? providers[0] : latest])
  })
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  await page.get('#git-namespace').setValue('draft')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.get<HTMLInputElement>('#git-namespace').element.value).toBe('draft')
  expect(page.get('[role="alert"]').text()).toBe('Reopen the editor.')
  await named(page, 'Cancel').trigger('click')
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  expect(page.get<HTMLInputElement>('#git-namespace').element.value).toBe('latest')
  expect(sent.map((r) => r.method)).toEqual(['GET', 'POST', 'GET'])
  page.unmount()
})

test('a rejected token does not silently reuse a stored one when correcting a name', async () => {
  const sent = stubFetch((_url, init) =>
    init?.method === 'POST'
      ? answer({ detail: 'Check repository read access.' }, 503)
      : answer(providers),
  )
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  await page.get('#git-namespace').setValue('corrected')
  const token = page.get<HTMLInputElement>('#git-pat')
  await token.setValue('new-canary')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(token.element.required).toBe(true)
  expect(named(page, 'Verify and save').element.disabled).toBe(true)
  expect(page.get('#git-token-help').text()).not.toContain('Leave blank')
  await named(page, 'Keep saved token instead').trigger('click')
  expect(token.element.value).toBe('')
  expect(token.element.required).toBe(false)
  expect(named(page, 'Verify and save').element.disabled).toBe(false)
  expect(sent.filter((r) => r.method === 'POST')).toHaveLength(1)
  page.unmount()
})

test('a verified save with an unconfirmed keyring cleanup warns without exposing a secret', async () => {
  const confirmed = { ...providers[0], cleanup_pending: true, token: 'fixture-only' }
  stubFetch((_url, init) => answer(init?.method === 'POST' ? confirmed : providers))
  const page = mount(GitProviders, { attachTo: document.body, global: providerGlobal })
  await flushPromises()
  await page.get('[role="listitem"] button').trigger('click')
  await flushPromises()
  await page.get('#git-pat').setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.text()).toContain('northwind saved.')
  expect(page.get('[role="alert"]').text()).toContain('previous token')
  expect(page.html()).not.toContain('fixture-only')
  expect(testQueryClient().getQueryData(['git-providers'])).toEqual(providers)
  page.unmount()
})
