import {
  enableAutoUnmount,
  flushPromises,
  mount,
  RouterLinkStub,
  type VueWrapper,
} from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import TicketSkills from '@/components/ticket/TicketSkills.vue'
import { answer, stubFetch } from '../../../support/board'
import { named } from '../../../support/overlay'

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())

const base = '/api/tickets/web/CF-3'
const lint = 'team:lint'
const check = 'team:check'
const initial = { available: [lint, check], selected: null }
async function click(page: VueWrapper, name: string) {
  await named(page, name).trigger('click')
  await flushPromises()
}

async function show() {
  const page = mount(TicketSkills, {
    props: { base },
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
  await click(page, 'Plugin skills')
  return page
}
const checks = (page: VueWrapper) =>
  page.findAll('[role="checkbox"]').map((box) => box.attributes('aria-checked'))
async function toggle(page: VueWrapper, index: number) {
  const box = page.findAll('[role="checkbox"]')[index]
  if (!box) throw new Error('Expected a ticket skill option')
  await box.trigger('click')
  await flushPromises()
}
const save = 'Save ticket skills'

test('a folded skill picker keeps unsaved edits and flags choices no longer installed', async () => {
  let available = initial.available
  const sent = stubFetch((_url, init) =>
    init?.method === 'PUT' ? answer({ notice: 'Saved' }) : answer({ available, selected: null }),
  )
  const page = await show()
  await toggle(page, 0)
  await toggle(page, 1)
  expect(checks(page)).toEqual(['false', 'false', 'true'])
  await click(page, 'Plugin skills')
  expect(page.text()).toContain('Unsaved changes')
  available = [lint]
  await click(page, 'Plugin skills')
  expect(checks(page)).toEqual(['false', 'false'])
  expect(page.get('[role="alert"]').text()).toContain(check)
  expect(named(page, save).attributes('disabled')).toBeDefined()
  await click(page, 'Remove unavailable')
  await click(page, save)
  expect(sent.filter((r) => r.method === 'PUT')).toEqual([
    { method: 'PUT', url: base + '/plugin-skills', body: { selected: [] } },
  ])
  expect(page.text()).toContain('Saved for future runs.')
  expect(page.text()).not.toContain('Unsaved changes')
})

test('loading, malformed items and a failed read each give distinct feedback and allow recovery', async () => {
  let release!: (response: Response) => void
  const answers = [
    new Promise<Response>((resolve) => {
      release = resolve
    }),
    answer({ available: [false], selected: null }),
    answer({ available: [], selected: 'all' }),
    answer({ available: [], selected: null }),
  ]
  const sent = stubFetch(() => answers.shift() ?? answer({}, 500))
  const page = await show()
  expect(page.text()).toContain('Loading ticket skills')
  expect(page.find('[role="checkbox"]').exists()).toBe(false)
  await click(page, 'Plugin skills')
  await click(page, 'Plugin skills')
  expect(sent).toHaveLength(1)
  release(answer({ detail: 'Skill catalogue is unavailable.' }, 503))
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toBe('Skill catalogue is unavailable.')
  for (let i = 0; i < 2; i++) {
    await click(page, 'Read again')
    expect(page.get('[role="alert"]').text()).toContain('invalid ticket skill list')
  }
  await click(page, 'Read again')
  expect(page.find('[role="alert"]').exists()).toBe(false)
  expect(page.get('[data-empty-line] [data-slot="empty"]').text()).toContain(
    'No plugin skills are enabled',
  )
  expect(page.getComponent(RouterLinkStub).props('to')).toBe('/agents?tab=skills')
  expect(named(page, save).attributes('disabled')).toBeDefined()
  expect(sent.every((item) => item.method === 'GET')).toBe(true)
})

test('a refused save stays visible after collapse and retry keeps the draft until discarded', async () => {
  let release!: (response: Response) => void
  const pending = new Promise<Response>((resolve) => {
    release = resolve
  })
  const sent = stubFetch((_url, init) => (init?.method === 'PUT' ? pending : answer(initial)))
  const page = await show()
  await toggle(page, 0)
  await toggle(page, 1)
  await click(page, save)
  expect(page.text()).toContain('Saving ticket skills')
  expect(named(page, save).attributes('disabled')).toBeDefined()
  expect(page.get('[role="checkbox"]').attributes('disabled')).toBeDefined()
  await click(page, 'Plugin skills')
  release(answer({ detail: 'Skill list changed. Reopen the picker.' }, 400))
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toContain('Skill list changed')
  await click(page, 'Plugin skills')
  expect(page.find('[role="alert"]').exists()).toBe(false)
  expect(checks(page)).toEqual(['false', 'false', 'true'])
  await click(page, 'Discard changes')
  expect(checks(page)).toEqual(['true'])
  expect(sent.filter((item) => item.method === 'PUT').map((item) => item.body)).toEqual([
    { selected: [check] },
  ])
})

test('a failed refresh blocks stale writes until the list recovers and defaults are explicit', async () => {
  let online = true
  const sent = stubFetch((_url, init) => {
    if (init?.method === 'PUT') return answer({ notice: 'Saved' })
    if (!online) return answer({ detail: 'Read failed.' }, 503)
    return answer({ ...initial, selected: [] })
  })
  const page = await show()
  expect(checks(page)).toEqual(['false', 'false', 'false'])
  await toggle(page, 0)
  online = false
  await click(page, 'Plugin skills')
  await click(page, 'Plugin skills')
  expect(named(page, save).attributes('disabled')).toBeDefined()
  expect(checks(page)).toEqual(['true'])
  online = true
  await click(page, 'Read again')
  await click(page, save)
  expect(sent.at(-1)?.body).toEqual({ selected: null })
  expect(named(page, save).attributes('disabled')).toBeDefined()
})

test('unavailable saved choices are named until explicitly removed', async () => {
  const sent = stubFetch((_url, init) =>
    init?.method === 'PUT'
      ? answer({ notice: 'Saved' })
      : answer({ ...initial, selected: ['retired:skill', lint] }),
  )
  const page = await show()
  expect(page.get('[role="alert"]').text()).toContain('retired:skill')
  expect(named(page, save).attributes('disabled')).toBeDefined()
  await click(page, 'Remove unavailable')
  await click(page, save)
  expect(sent.at(-1)?.body).toEqual({ selected: [lint] })
})
