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
