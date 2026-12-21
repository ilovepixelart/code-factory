import { INLINE, named } from '../../support/overlay'
// The server refuses a new entry without a source (`memory::check_new`) whatever its kind, and
// an edit of an existing entry never asks for one (`memory::edited`): the form says so before the
// click, only for the first.

import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import { labelled, validated } from '../../support/form'
import { MEMORY_KINDS, type MemoryKind } from '@/lib/memory'
import MemoryForm from '@/components/MemoryForm.vue'

enableAutoUnmount(afterEach)
type MemoryDraft = InstanceType<typeof MemoryForm>['$props']['start']

const start = (kind: MemoryKind, source = ''): MemoryDraft => ({
  kind,
  statement: 'Gate it',
  why: '',
  source,
  guard: '',
})

function form(draft: MemoryDraft, requireSource: boolean) {
  return mount(MemoryForm, {
    attachTo: document.body,
    global: { stubs: { Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
    props: {
      description: 'sample',
      name: 'Entry',
      start: draft,
      submit: 'Add',
      error: '',
      busy: false,
      requireSource,
    },
  })
}

const submit = (view: ReturnType<typeof form>) => view.get('button[type="submit"]')
const source = (view: ReturnType<typeof form>) => labelled(view, 'Source')

test.each(MEMORY_KINDS.map(([kind]) => kind))(
  'a_new_%s_without_a_source_says_so_and_cannot_be_added',
  async (kind) => {
    const view = form(start(kind), true)

    expect(view.text()).toContain(
      'Required: where the entry comes from, such as a ticket or a file',
    )
    expect(submit(view).attributes('disabled')).toBeDefined()
    await source(view).setValue('   ')
    expect(submit(view).attributes('disabled')).toBeDefined()
    await source(view).setValue('CF-1')
    expect(submit(view).attributes('disabled')).toBeUndefined()
  },
)

test('an_entry_edited_without_a_source_stays_savable_and_shows_no_requirement', () => {
  const view = form(start('rule'), false)

  expect(view.text()).not.toContain('Required')
  expect(submit(view).attributes('disabled')).toBeUndefined()
})

test('an owner can clear the last active day when keeping a lesson', async () => {
  const view = form({ ...start('lesson'), expires: '2027-05-15' }, false)
  const expires = view.get<HTMLInputElement>('input[name="expires"]')
  expect(expires.element.value).toBe('2027-05-15')
  await expires.setValue('')
  await view.get('form').trigger('submit')
  await vi.waitFor(() => {
    expect(view.emitted('save')?.[0]?.[0]).toMatchObject({ expires: '' })
  })
})

test('switching to a lesson saves its guard and why and blocks submission while saving', async () => {
  const view = form(start('rule', 'CF-3'), true)
  await named(view, 'Lesson').trigger('click')
  await labelled(view, 'Guard').setValue('pnpm check')
  await labelled(view, 'Why').setValue('Catch missing imports')
  await view.setProps({ busy: true })
  expect(named(view, 'Cancel').element.disabled).toBe(true)
  expect(submit(view).attributes('aria-busy')).toBe('true')
  expect(submit(view).get('[role="status"]').attributes('aria-hidden')).toBe('true')
  await view.get('form').trigger('submit')
  await validated()
  expect(view.emitted('save')).toBeUndefined()
  await view.setProps({ busy: false })
  await view.get('form').trigger('submit')
  await validated()
  expect(view.emitted('save')).toEqual([
    [{ ...start('lesson', 'CF-3'), guard: 'pnpm check', why: 'Catch missing imports' }],
  ])
})
