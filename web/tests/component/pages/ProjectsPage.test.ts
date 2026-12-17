import { flushPromises, mount } from '@vue/test-utils'
import { test, expect, vi } from 'vitest'
import { answer, stubFetch } from '../../support/board'
import ProjectsPage from '@/pages/ProjectsPage.vue'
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
            { ...base, name: 'api', publishes: false },
            { ...base, name: 'web', publishes: true, blockers: ['Missing git'] },
          ],
        })
      : answer({ workers: [] }),
  )
  const page = mount(ProjectsPage)
  await flushPromises()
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
  const page = mount(ProjectsPage)
  await flushPromises()
  expect(page.get('[data-section-empty]').text()).toContain('Track a repository from New ticket')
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
  const page = mount(ProjectsPage, { global: { stubs: { RepositorySetupCheck: true } } })
  await flushPromises()
  expect(page.get('[role=alert]').text()).toContain('repair the environment')
  const inspect = page.get('[aria-label="Inspect api"]')
  await inspect.trigger('click')
  expect(page.get('repository-setup-check-stub').attributes('repository')).toBe('api')
  await inspect.trigger('click')
  expect(inspect.attributes('aria-expanded')).toBe('false')
  page.unmount()
})
