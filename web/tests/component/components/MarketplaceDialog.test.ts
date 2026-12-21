import '../../support/select-fields'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test } from 'vitest'
import { answer, stubFetch } from '../../support/board'
import { INLINE, named } from '../../support/overlay'
import { answer as confirmAction, question } from '@/lib/confirm'
import PluginSkills from '@/components/PluginSkills.vue'

enableAutoUnmount(afterEach)
const registry = '/api/plugin-skills/marketplaces'
const repo = '/local/plugins'
const rev = 'b'.repeat(40)
const skill = 'skills/review/SKILL.md'
const saved = { name: 'team', source: repo, revision: rev, projects: {} }

async function mounted() {
  const view = mount(PluginSkills, {
    attachTo: document.body,
    global: { stubs: { Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
  await flushPromises()
  return view
}
async function edit(view: Awaited<ReturnType<typeof mounted>>) {
  await named(view, 'Add marketplace').trigger('click')
  const form = view.get('[role="dialog"][aria-label="Add marketplace"]')
  await form.get('#plugin-name').setValue('team')
  await form.get('#plugin-source').setValue(repo)
  return form
}
test('opening and cancelling is local and a rejected source stays editable', async () => {
  const sent = stubFetch((_url, init) =>
    init?.method === 'POST' ? answer({ detail: 'No committed skills' }, 400) : answer([]),
  )
  const view = await mounted()
  expect(view.get('[data-section-empty]').text()).toContain('No marketplaces')
  expect(view.find('form').exists()).toBe(false)
  await edit(view)
  await named(view, 'Cancel').trigger('click')
  await flushPromises()
  expect(view.find('form').exists()).toBe(false)
  await named(view, 'Add marketplace').trigger('click')
  expect(view.get<HTMLInputElement>('#plugin-name').element.value).toBe('')
  await view.get('#plugin-name').setValue('team')
  await view.get('#plugin-source').setValue(repo)
  await view.get('#plugin-revision').setValue(rev)
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(view.get('form [role=alert]').text()).toContain('No committed skills')
  expect(view.get<HTMLInputElement>('#plugin-source').element.value).toBe(repo)
  expect(sent.filter((call) => call.method === 'POST')).toEqual([
    { method: 'POST', url: registry, body: { name: 'team', source: repo, revision: rev } },
  ])
})

test('a confirmed connection followed by a failed list read retries the read only', async () => {
  let reads = 0
  const calls = stubFetch((url, init) => {
    if (url !== registry) return answer(['web'])
    if (init?.method === 'POST') return answer({ notice: 'Marketplace connected' })
    reads += 1
    if (reads === 2) return answer({ detail: 'Read unavailable' }, 503)
    return answer(reads === 1 ? [] : [saved])
  })
  const view = await mounted()
  const draft = await edit(view)
  await draft.trigger('submit')
  await flushPromises()
  expect(view.find('form').exists()).toBe(false)
  expect(view.get('[role="alert"]').text()).toContain('Read unavailable')
  expect(view.text()).toContain('Marketplace connected')
  expect(view.text()).not.toContain('No marketplaces')
  await named(view, 'Read again').trigger('click')
  await flushPromises()
  expect(view.text()).toContain(repo)
  expect(view.find('[role="alert"]').exists()).toBe(false)
  expect(calls.filter((c) => c.url === registry && c.method === 'POST')).toHaveLength(1)
})

test('adding a marketplace leaves an unsaved selection and its catalog alone', async () => {
  let connected = false
  const current = { ...saved, name: 'first', source: '/local/first' }
  const calls = stubFetch((url, init) => {
    if (url === registry) {
      if (init?.method === 'POST') {
        connected = true
        return answer({ notice: 'Marketplace connected' })
      }
      return answer(connected ? [current, saved] : [current])
    }
    if (url.endsWith('/catalog')) return answer({ revision: rev, paths: [skill] })
    if (url.endsWith('/details')) return answer({ [skill]: { description: 'Review UI' } })
    return answer(['web'])
  })
  const view = await mounted()
  await named(view, 'Browse skills').trigger('click')
  await flushPromises()
  await view.get('[role="checkbox"]').trigger('click')
  const draft = await edit(view)
  await draft.trigger('submit')
  await flushPromises()
  expect(view.get('[aria-current=true]').attributes('aria-label')).toBe('first')
  expect(question.answer).toBeNull()
  expect(view.get('[role="checkbox"]').attributes('aria-checked')).toBe('true')
  expect(view.text()).toContain('Save 1 for web')
  expect(view.text()).toContain(repo)
  expect(calls.filter((call) => call.url.endsWith('/catalog'))).toHaveLength(1)
  expect(calls.some((call) => call.url.includes('/projects/'))).toBe(false)
})

test('rejects credentials before submission and prevents a duplicate write while pending', async () => {
  const pending: ((value: Response) => void)[] = []
  const calls = stubFetch((_url, init) =>
    init?.method === 'POST'
      ? new Promise<Response>((resolve) => pending.push(resolve))
      : answer([]),
  )
  const view = await mounted()
  const form = await edit(view)
  const field = form.get('#plugin-source')
  await field.setValue('https://user@github.com/org/skills')
  await form.trigger('submit')
  expect(field.attributes('aria-invalid')).toBe('true')
  expect(form.get('[role="alert"]').text()).toContain('without credentials')
  expect(pending).toHaveLength(0)
  await field.setValue('https://github.com/org/skills')
  await form.trigger('submit')
  expect(form.get('fieldset').attributes('disabled')).toBeDefined()
  await form.trigger('submit')
  expect(pending).toHaveLength(1)
  pending[0]?.(answer({ detail: 'Unavailable' }, 400))
  await flushPromises()
  expect(form.get('[role="alert"]').text()).toContain('Unavailable')
  expect(field.attributes('aria-invalid')).toBe('false')
  expect(calls.filter((c) => c.method === 'POST')).toEqual([
    {
      method: 'POST',
      url: registry,
      body: { name: 'team', source: 'https://github.com/org/skills', revision: 'HEAD' },
    },
  ])
})

test('disconnecting an unused marketplace requires confirmation and refreshes the list', async () => {
  let connected = true
  const calls = stubFetch((url, init) => {
    if (init?.method === 'DELETE') {
      connected = false
      return answer({ notice: 'Removed' })
    }
    return answer(url === registry && connected ? [saved] : [])
  })
  const view = await mounted()
  await named(view, 'Disconnect').trigger('click')
  expect(question.title).toBe('Disconnect marketplace')
  confirmAction(false)
  await flushPromises()
  expect(connected).toBe(true)
  await named(view, 'Disconnect').trigger('click')
  confirmAction(true)
  await flushPromises()
  expect(calls.filter((c) => c.method === 'DELETE').map((c) => c.url)).toEqual([registry + '/team'])
  expect(view.get('[data-section-empty]').text()).toContain('No marketplaces')
  expect(view.get('output').text()).toContain('disconnected')
})
