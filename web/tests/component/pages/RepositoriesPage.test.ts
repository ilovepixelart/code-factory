import { flushPromises, mount } from '@vue/test-utils'
import { test, expect, vi } from 'vitest'
import { answer, stubFetch, goldenBoard, provideBoard } from '../../support/board'
import { INLINE, named, isOpen } from '../../support/overlay'
import RepositoriesPage from '@/pages/RepositoriesPage.vue'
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
  expect(groups.findAll('a').map((link) => link.attributes('href'))).toEqual([
    '/tickets/api/CF-1',
    '/tickets/web/CF-1',
  ])
  page.unmount()
  vi.unstubAllGlobals()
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
