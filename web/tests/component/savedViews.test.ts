import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import FilterMenu from '@/components/board/FilterMenu.vue'
import CommandMenu from '@/components/CommandMenu.vue'
import { answer as confirm, question } from '@/lib/confirm'
import SavedViews from '@/components/board/SavedViews.vue'
import { PopoverContent } from '@/components/ui/popover'
import { notice } from '@/lib/notice'
import { answer, deferred, memoryRouter, provideBoard } from '../support/board'
import { overlayHost, INLINE, named, openMenu } from '../support/overlay'

afterEach(() => {
  confirm(false)
  vi.unstubAllGlobals()
})

test('saved_view_menus_save_open_delete_and_report_errors', async () => {
  const views: { name: string; query: string }[] = []
  const fetch = vi.fn((_path: string, init?: RequestInit) => {
    if (init?.method === 'POST') views.push(JSON.parse(init.body as string))
    if (init?.method === 'DELETE') views.splice(0)
    return Promise.resolve(answer(init?.method ? {} : [...views]))
  })
  vi.stubGlobal('fetch', fetch)
  const router = memoryRouter()
  const query =
    'type=bug&type=feature&label=ui&priority=high&assignee=AL&repository=sample&blocked=1&questions=1&agent=1&q=hello+world&future=kept'
  await router.push(`/tickets?${query}`)
  const menu = mount(FilterMenu, {
    attachTo: overlayHost(),
    props: {
      query: [],
      options: {},
      toggleUrl: () => '',
      clearUrl: '/tickets',
    },
    global: { plugins: [router], stubs: INLINE },
  })
  await openMenu(menu, 'button[aria-haspopup="dialog"]')
  await menu.get('input').setValue('Bugs')
  await menu.get('form').trigger('submit')
  await flushPromises()
  expect(views).toStrictEqual([{ name: 'Bugs', query }])
  expect(menu.get('a[href*="future=kept"]').attributes('href')).toBe(`/tickets?${query}`)
  const commands = mount(CommandMenu, {
    attachTo: overlayHost(),
    global: {
      plugins: [router],
      provide: provideBoard(),
      stubs: INLINE,
    },
  })
  await (commands.vm as unknown as { open: () => Promise<void> }).open()
  await flushPromises()
  expect(commands.text()).toContain('Bugssaved view')
  const remove = menu.get('button[aria-label="Delete view Bugs"]')
  await remove.trigger('click')
  const outside = new Event('interactOutside', { cancelable: true })
  menu.getComponent(PopoverContent).vm.$emit('interactOutside', outside)
  expect(outside.defaultPrevented).toBe(true)
  expect(question.title).toBe('Delete saved view')
  expect(question.text).toContain('Bugs')
  expect(question.undoable).toBe(false)
  confirm(false)
  await flushPromises()
  expect(views).toHaveLength(1)
  await remove.trigger('click')
  confirm(true)
  await flushPromises()
  expect(menu.find('a[href*="future=kept"]').exists()).toBe(false)
  expect(commands.text()).not.toContain('Bugssaved view')
  await commands.get('input[role="combobox"]').setValue('zzzzzzzzzzz')
  await flushPromises()
  expect(commands.get('[data-slot="empty"][role="status"]').text()).toBe('Nothing matches.')
  expect(commands.get('[role="listbox"]').find('[role="status"]').exists()).toBe(false)
  await commands.get('input[role="combobox"]').setValue('')
  expect(commands.find('[data-slot="empty"]').exists()).toBe(false)
  fetch.mockImplementation(() => Promise.resolve(answer({ detail: 'Cannot save view' }, 409)))
  await menu.get('input').setValue('Bugs')
  await menu.get('form').trigger('submit')
  await flushPromises()
  expect((menu.get('input').element as HTMLInputElement).value).toBe('Bugs')
  expect(menu.text()).toContain('Cannot save view')
  fetch.mockImplementation(() => Promise.resolve(answer({ unexpected: 'shape' })))
  await (commands.vm as unknown as { open: () => Promise<void> }).open()
  await flushPromises()
  expect(notice.text).toBe('Saved views could not be read')
  expect(commands.text()).toContain('Go to Tickets')
  menu.unmount()
  commands.unmount()
})

async function opened(path = '/tickets') {
  const router = memoryRouter()
  await router.push(path)
  const menu = mount(SavedViews, {
    attachTo: overlayHost(),
    global: { plugins: [router], stubs: INLINE },
  })
  await openMenu(menu, 'button[aria-haspopup="dialog"]')
  return menu
}

test('saving keeps the entire query, excludes the fragment and preserves a newer draft', async () => {
  const post = deferred<Response>()
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(answer([]))
    .mockReturnValueOnce(post.promise)
    .mockResolvedValueOnce(answer([{ name: 'Support', query: 'q=warranty?' }]))
  vi.stubGlobal('fetch', fetch)
  const menu = await opened('/tickets?q=warranty?#notes')
  expect(menu.get('[data-slot="empty"][role="status"]').text()).toContain('No saved views')
  const input = menu.get('input')
  await input.setValue('Support')
  await menu.get('form').trigger('submit')
  await menu.get('form').trigger('submit')
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(fetch).toHaveBeenLastCalledWith(
    '/api/views',
    expect.objectContaining({
      method: 'POST',
      body: JSON.stringify({ name: 'Support', query: 'q=warranty?' }),
    }),
  )
  await input.setValue('Next week')
  post.resolve(answer({}))
  await flushPromises()
  expect((input.element as HTMLInputElement).value).toBe('Next week')
  expect(menu.get('a').text()).toBe('Support')
  const outside = new Event('interactOutside', { cancelable: true })
  menu.getComponent(PopoverContent).vm.$emit('interactOutside', outside)
  expect(outside.defaultPrevented).toBe(false)
  await menu.get('a').trigger('click')
  await flushPromises()
  expect(menu.get('button[aria-haspopup="dialog"]').attributes('aria-expanded')).toBe('false')
  menu.unmount()
})

test('retry after a successful save only reads the list and keeps the accepted entry', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(answer([]))
    .mockResolvedValueOnce(answer({}))
    .mockResolvedValueOnce(answer({ detail: 'Views offline' }, 503))
    .mockResolvedValueOnce(answer([{ name: 'Triage', query: '' }]))
  vi.stubGlobal('fetch', fetch)
  const menu = await opened()
  await menu.get('input').setValue('Triage')
  await menu.get('form').trigger('submit')
  await flushPromises()
  expect(menu.text()).toContain('Views offline')
  expect(menu.get('a').text()).toBe('Triage')
  expect(named(menu, 'Delete view Triage').element.disabled).toBe(true)
  await named(menu, 'Read again').trigger('click')
  await flushPromises()
  expect(menu.text()).not.toContain('Views offline')
  expect(named(menu, 'Delete view Triage').element.disabled).toBe(false)
  expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  menu.unmount()
})

test('a refused deletion leaves the view available and explains why', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(answer([{ name: 'Review', query: '' }]))
    .mockResolvedValueOnce(answer({ detail: 'Could not remove Review' }, 409))
  vi.stubGlobal('fetch', fetch)
  const menu = await opened()
  await named(menu, 'Delete view Review').trigger('click')
  confirm(true)
  await flushPromises()
  expect(menu.text()).toContain('Could not remove Review')
  expect(menu.get('a').text()).toBe('Review')
  expect(named(menu, 'Delete view Review').element.disabled).toBe(false)
  menu.unmount()
})
