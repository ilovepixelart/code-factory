import { flushPromises, mount } from '@vue/test-utils'
import { test, expect, vi } from 'vitest'
import { answer, deferred, stubFetch, goldenBoard, provideBoard } from '../../support/board'
import { NEW_TICKET } from '@/lib/openTicket'
import { INLINE, named, isOpen } from '../../support/overlay'
import RepositoriesPage from '@/pages/RepositoriesPage.vue'
import ManagedRepository from '@/components/ManagedRepository.vue'
import { createMemoryHistory, createRouter } from 'vue-router'

test('provider filter distinguishes local and retained checkouts and fails closed on a source error', async () => {
  let fail = true
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/repositories', component: RepositoriesPage },
      { path: '/swarm', component: {} },
    ],
  })
  await router.push('/repositories?provider=north')
  const row = { commit: 'abc', environment_failed: false, blockers: [] }
  const sent = stubFetch((url) => {
    if (url.endsWith('/project-health'))
      return answer({
        repositories: ['web', 'local', 'other', 'unknown'].map((name) => ({ ...row, name })),
        unavailable_agents: [],
      })
    if (url.endsWith('/repository-sources'))
      return fail ? answer({}, 503) : answer({ web: 'north', local: null, other: 'east' })
    if (url.endsWith('/git-providers'))
      return answer([
        { id: 'north', host: 'github', namespace: 'northwind', repository_count: 2 },
        { id: 'archived', host: 'gitlab', namespace: 'past', repository_count: 1 },
      ])
    return answer({ workers: [] })
  })
  const page = mount(RepositoriesPage, {
    global: { plugins: [router], stubs: { Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
  await flushPromises()
  expect(page.text()).toContain('Could not refresh repository sources')
  expect(page.findAll('[role=listitem]')).toHaveLength(0)
  fail = false
  await named(page, 'Refresh report').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('1 tracked on this Factory')
  expect(page.text()).toContain('Saved links can remain')
  expect(page.findAll('[role=listitem]')).toHaveLength(1)
  expect(page.get('[role=listitem]').text()).toContain('Managed clone')
  page.getComponent(ManagedRepository).vm.$emit('created', 'local')
  await flushPromises()
  expect(router.currentRoute.value.fullPath).toBe('/repositories')
  expect(page.get('[role=listitem]').text()).toContain('local')
  await router.push('/repositories?provider=archived')
  await flushPromises()
  expect(page.text()).toContain('No tracked repositories for this provider')
  await router.push('/repositories?provider=missing')
  await flushPromises()
  expect(page.text()).toContain('no longer configured')
  expect(page.findAll('[role=listitem]')).toHaveLength(0)
  await page.get('a[href="/repositories"]').trigger('click')
  await flushPromises()
  expect(page.findAll('[role=listitem]')).toHaveLength(4)
  expect(page.text().match(/Local checkout/g)).toHaveLength(1)
  expect(page.text().match(/Managed clone/g)).toHaveLength(2)
  expect(sent.every((r) => r.method === 'GET')).toBe(true)
  page.unmount()
})
test('shows local health and filters failures without executing commands', async () => {
  const base = {
    commit: 'abc',
    dependencies: 'Unverified',
    gates: ['Ticket'],
    environment_failed: false,
    blockers: [],
  }
  const requests = stubFetch((url) =>
    url.endsWith('/project-health')
      ? answer({
          missing_credentials: ['reader'],
          unavailable_agents: [],
          repositories: [
            { ...base, name: 'api', dependencies: 'Setup completed', publishes: false },
            { ...base, name: 'web', publishes: true, blockers: ['Missing git'] },
          ],
        })
      : answer({ workers: [] }),
  )
  const page = mount(RepositoriesPage, {
    global: { stubs: { RouterLink: true, Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
  await flushPromises()
  expect(page.text()).toContain('Check recorded for this commit')
  expect(page.text()).toContain('Local review')
  expect(page.text()).toContain('Remote PR')
  expect(page.text()).toContain('reader')
  await page.get('button[aria-pressed]').trigger('click')
  expect(page.text()).not.toContain('Local review')
  expect(page.text()).toContain('Missing git')
  expect(requests.every((req) => req.method === 'GET')).toBe(true)
  page.unmount()
  vi.unstubAllGlobals()
})

test('names each default branch status with an action and keeps optional checks out of failures', async () => {
  const base = {
    commit: 'abc',
    dependencies: 'Not verified',
    gates: ['Main'],
    environment_failed: false,
    blockers: [],
  }
  stubFetch((url) =>
    url.endsWith('/project-health')
      ? answer({
          unavailable_agents: [],
          repositories: [
            { ...base, name: 'optional', gates: [] },
            { ...base, name: 'new' },
            { ...base, name: 'current', main_status: 'Passed' },
            { ...base, name: 'broken', main_status: 'Failed' },
            { ...base, name: 'missing-tip', commit: '' },
          ],
        })
      : answer({ workers: [] }),
  )
  const page = mount(RepositoriesPage, {
    global: { stubs: { RouterLink: true, Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
  await flushPromises()
  expect(page.text()).toContain('Settings → Checks')
  expect(page.text()).toContain('Use Inspect to verify')
  expect(page.text()).toContain('Current commit and settings')
  await page.get('button[aria-pressed]').trigger('click')
  expect(page.findAll('[role=listitem]')).toHaveLength(2)
  expect(page.text()).toContain('Inspect the failure and retry')
  expect(page.text()).toContain('Check the default branch')
  page.unmount()
  vi.unstubAllGlobals()
})

test('explains how to add the first project and identifies a stopped scheduler', async () => {
  stubFetch((url) =>
    url.endsWith('/project-health')
      ? answer({ repositories: [], unavailable_agents: [] })
      : answer({ workers: [{ name: 'follower', state: 'stopped' }] }),
  )
  const page = mount(RepositoriesPage, {
    global: { stubs: { RouterLink: true, Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
  await flushPromises()
  expect(page.get('[data-section-empty]').text()).toContain('Choose a provider and repository')
  expect(page.get('[role=alert]').text()).toContain('scheduler on this host stopped')
  page.unmount()
})

test('opens and closes setup details for a failed environment', async () => {
  stubFetch((url) =>
    url.endsWith('/project-health')
      ? answer({
          repositories: [{ name: 'api', commit: 'abc', environment_failed: true, blockers: [] }],
          unavailable_agents: [],
        })
      : answer({ workers: [] }),
  )
  const page = mount(RepositoriesPage, {
    global: {
      stubs: {
        RepositorySetupCheck: true,
        RouterLink: true,
        Teleport: { ...INLINE.Teleport, inheritAttrs: false },
      },
    },
  })
  await flushPromises()
  expect(page.get('[role=alert]').text()).toContain('repair the environment')
  const inspect = page.get('[aria-label="Inspect api"]')
  await inspect.trigger('click')
  expect(page.get('repository-setup-check-stub').attributes('repository')).toBe('api')
  await inspect.trigger('click')
  expect(inspect.attributes('aria-expanded')).toBe('false')
  page.unmount()
})

test('active groups link matching ticket numbers to their own repositories and hide completed groups', async () => {
  const board = goldenBoard()
  board.ticket_prefixes = { api: 'ATD' }
  const card = board.columns.spec[0]
  if (!card) throw new Error('Missing fixture card')
  const group = { ...card, id: 'CF-1', labels: ['group-abcdef123456'], runs: [] }
  board.columns.spec = [
    { ...group, repository: 'api' },
    { ...card, labels: [] },
  ]
  board.columns.build = []
  board.columns.merged = [
    { ...group, repository: 'web', stage: 'merged' },
    { ...group, repository: 'done', stage: 'merged', labels: ['group-000000000000'] },
  ]
  stubFetch((url) =>
    answer(
      url.endsWith('/project-health')
        ? { repositories: [], unavailable_agents: [] }
        : { workers: [] },
    ),
  )
  const page = mount(RepositoriesPage, {
    global: {
      stubs: { RouterLink: true, Teleport: { ...INLINE.Teleport, inheritAttrs: false } },
      provide: provideBoard(board),
    },
  })
  await flushPromises()
  const groups = page.get('[aria-label="Active work packages"]')
  expect(groups.text()).toContain('1 of 2 merged')
  expect(groups.text()).toContain('api · ATD-1')
  expect(groups.text()).toContain('web · CF-1')
  expect(groups.findAll('a').map((link) => link.attributes('href'))).toEqual([
    '/tickets/api/CF-1',
    '/tickets/web/CF-1',
  ])
  page.unmount()
  vi.unstubAllGlobals()
})

test('tracked repositories are usable before readiness and keep focus when checks arrive', async () => {
  const scan = deferred<Response>()
  const ticket = vi.fn()
  const sent = stubFetch((url) => {
    if (url.endsWith('/project-health')) return scan.promise
    if (url.endsWith('/repository-sources')) return answer({ api: null, web: 'upstream' })
    return answer({ workers: [] })
  })
  const page = mount(RepositoriesPage, {
    attachTo: document.body,
    global: {
      provide: { [NEW_TICKET as symbol]: ticket },
      stubs: { RouterLink: true, Teleport: { ...INLINE.Teleport, inheritAttrs: false } },
    },
  })
  await flushPromises()
  expect(page.findAll('[role=listitem]')).toHaveLength(2)
  expect(page.text()).toContain('Checking local repositories')
  expect(page.text()).not.toMatch(
    /Last scan|Needs attention|No default branch|No reported failures/,
  )
  expect(
    page.get('[aria-label="Repository settings for web"]').attributes('disabled'),
  ).toBeUndefined()
  const button = page.get<HTMLButtonElement>('[aria-label="New ticket for web"]')
  button.element.focus()
  await button.trigger('click')
  expect(ticket).toHaveBeenCalledWith('web')
  scan.resolve(
    answer({
      repositories: [
        { name: 'web', commit: 'abc', blockers: ['Missing git'], environment_failed: false },
      ],
      unavailable_agents: [],
    }),
  )
  await flushPromises()
  expect(page.findAll('[role=listitem]')).toHaveLength(1)
  expect(document.activeElement).toBe(button.element)
  expect(page.text()).toContain('Missing git')
  expect(page.text()).toContain('Needs attention (1)')
  expect(sent.filter((r) => r.url.endsWith('/repository-sources'))).toHaveLength(1)
  page.unmount()
})

test('the provider filter still applies when the first scan fails', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/repositories', component: RepositoriesPage },
      { path: '/swarm', component: {} },
    ],
  })
  await router.push('/repositories?provider=north')
  stubFetch((url) => {
    if (url.endsWith('/project-health')) return answer({}, 503)
    if (url.endsWith('/repository-sources'))
      return answer({ api: null, web: 'north', docs: 'east' })
    if (url.endsWith('/git-providers'))
      return answer([{ id: 'north', host: 'github', namespace: 'northwind', repository_count: 1 }])
    return answer({ workers: [] })
  })
  const page = mount(RepositoriesPage, {
    global: { plugins: [router], stubs: { Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
  await flushPromises()
  expect(page.findAll('h3').map((heading) => heading.text())).toEqual(['web'])
  expect(page.text()).toContain('Could not load repository readiness')
  expect(page.text()).not.toMatch(/Checking|Last scan|Needs attention|No reported failures/)
  expect(page.find('[aria-label="New ticket for web"]').exists()).toBe(true)
  page.unmount()
})

test('readiness distinguishes pending, failed and recovered scans', async () => {
  let fail = true
  stubFetch((url) =>
    url.endsWith('/project-health')
      ? fail
        ? answer({ detail: 'failure' }, 500)
        : answer({ repositories: [], unavailable_agents: [] })
      : answer({ workers: [] }),
  )
  const page = mount(RepositoriesPage, {
    global: { stubs: { RouterLink: true, Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
  expect(page.text()).toContain('Checking local repositories')
  expect(page.text()).not.toContain('Waiting for')
  await flushPromises()
  expect(page.text()).toContain('Could not load repository readiness')
  fail = false
  await page.get('header button').trigger('click')
  await flushPromises()
  expect(page.text()).not.toContain('Could not load')
  fail = true
  await page.get('header button').trigger('click')
  await flushPromises()
  expect(page.text()).toContain('Showing the last successful scan')
  page.unmount()
  vi.unstubAllGlobals()
})

test('opening Add repository loads providers on demand and recovers a failed lookup', async () => {
  let reads = 0
  const sent = stubFetch((url) => {
    if (url.endsWith('/git-providers')) return ++reads === 1 ? answer({}, 503) : answer([])
    return answer(
      url.endsWith('/project-health')
        ? { repositories: [], unavailable_agents: [] }
        : { workers: [] },
    )
  })
  const page = mount(RepositoriesPage, {
    attachTo: document.body,
    global: { stubs: { RouterLink: true, Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
  await flushPromises()
  expect(reads).toBe(0)
  const add = named(page, 'Add repository')
  expect(add.attributes('aria-haspopup')).toBe('dialog')
  await add.trigger('click')
  await flushPromises()
  expect(isOpen(page)).toBe(true)
  expect(page.get('[role="dialog"]').text()).toContain('Unable to load providers')
  await named(page, 'Try again').trigger('click')
  await flushPromises()
  expect(page.get('[role="dialog"]').text()).toContain('Set up a Git provider')
  await named(page, 'Cancel').trigger('click')
  await flushPromises()
  expect(isOpen(page)).toBe(false)
  expect(sent.every((req) => req.method === 'GET')).toBe(true)
  page.unmount()
  vi.unstubAllGlobals()
})
