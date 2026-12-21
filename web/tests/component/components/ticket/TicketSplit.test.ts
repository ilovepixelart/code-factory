import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import { ref } from 'vue'
import { answer, stubFetch } from '../../../support/board'
import { INLINE, named, escape, isOpen } from '../../../support/overlay'
import { TICKET_FORM, useTicketTasks } from '@/components/ticket/context'
import { clear, notice } from '@/lib/notice'
import TicketSplit from '@/components/ticket/TicketSplit.vue'

enableAutoUnmount(afterEach)
afterEach(() => {
  clear()
  vi.unstubAllGlobals()
})

const path = '/api/tickets/sample/CF-2'
async function edit(refresh = vi.fn(() => Promise.resolve())) {
  const base = ref(path)
  const ticket = { base, refresh, ...useTicketTasks(base, refresh) }
  const view = mount(TicketSplit, {
    attachTo: document.body,
    global: { provide: { [TICKET_FORM as symbol]: ticket }, stubs: INLINE },
  })
  await named(view, 'Split').trigger('click')
  await flushPromises()
  return { view, refresh, ticket }
}

test('a dismissed brief stays local until Cancel discards it', async () => {
  const calls = stubFetch(() => answer({}))
  const { view } = await edit()
  expect(view.get('form').attributes('aria-label')).toBe('Split ticket')
  const brief = view.get('textarea')
  const label = view.get('label')
  expect(label.attributes('for')).toBe(brief.attributes('id'))
  expect(brief.attributes('aria-labelledby')).toBeTruthy()
  expect(brief.attributes('aria-labelledby')).toBe(label.attributes('id'))
  expect(named(view, 'Start split').attributes('disabled')).toBeDefined()
  await view.get('textarea').setValue('One child per check')
  await escape(view)
  expect(isOpen(view)).toBe(false)
  await named(view, 'Split').trigger('click')
  await flushPromises()
  expect(view.get<HTMLTextAreaElement>('textarea').element.value).toBe('One child per check')
  await named(view, 'Cancel').trigger('click')
  await flushPromises()
  await named(view, 'Split').trigger('click')
  await flushPromises()
  expect(view.get<HTMLTextAreaElement>('textarea').element.value).toBe('')
  expect(calls).toHaveLength(0)
})

test('a refused split keeps the brief for one retry and a pending launch cannot be repeated', async () => {
  const pending: ((r: Response) => void)[] = []
  const calls = stubFetch(() => new Promise<Response>((resolve) => pending.push(resolve)))
  const { view, refresh } = await edit()
  await view.get('textarea').setValue('Two deliverables')
  await view.get('form').trigger('submit')
  await view.get('form').trigger('submit')
  expect(pending).toHaveLength(1)
  expect(named(view, 'Cancel').attributes('disabled')).toBeDefined()
  pending[0]?.(answer({ detail: 'Agents stopped' }, 409))
  await flushPromises()
  expect(view.get('form [role=alert]').text()).toContain('Agents stopped')
  expect(view.get<HTMLTextAreaElement>('textarea').element.value).toBe('Two deliverables')
  expect(refresh).not.toHaveBeenCalled()
  await view.get('form').trigger('submit')
  pending[1]?.(answer({ notice: 'Started split' }, 201))
  await flushPromises()
  expect(isOpen(view)).toBe(false)
  expect(refresh).toHaveBeenCalledOnce()
  expect(calls).toEqual(
    Array(2).fill({ url: path + '/split', method: 'POST', body: { brief: 'Two deliverables' } }),
  )
  expect(notice.text).toBe('Started split')
})

test('a failed refresh after launch leaves the split accepted', async () => {
  const calls = stubFetch(() => answer({ notice: 'Starting' }, 201))
  const { view } = await edit(vi.fn().mockRejectedValue(new Error('Offline')))
  await view.get('textarea').setValue('Plan a rollout')
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(isOpen(view)).toBe(false)
  expect(notice.text).toContain('Split started')
  expect(notice.text).toContain('refresh')
  expect(calls).toHaveLength(1)
})

test('a late refusal after leaving the ticket is still announced', async () => {
  const pending: ((r: Response) => void)[] = []
  stubFetch(() => new Promise<Response>((resolve) => pending.push(resolve)))
  const { view } = await edit()
  await view.get('textarea').setValue('Review')
  await view.get('form').trigger('submit')
  view.unmount()
  pending[0]?.(answer({ detail: 'Cannot start yet' }, 409))
  await flushPromises()
  expect(notice.text).toBe('Cannot start yet')
  expect(notice.error).toBe(true)
})
