import { mount, flushPromises } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import AtlassianManual from '@/components/AtlassianManual.vue'
import PropertyFold from '@/components/ticket/PropertyFold.vue'

test('an inline disclosure shows the same state to sighted and assistive technology users', async () => {
  const view = mount(AtlassianManual)
  const button = view.get('button')
  expect(button.attributes('type')).toBe('button')
  expect(button.text()).toBe('Manual API token setup')
  expect(button.attributes('aria-expanded')).toBe('false')
  expect(button.attributes('data-state')).toBe('closed')
  const arrow = button.get('svg')
  expect(arrow.attributes('aria-hidden')).toBe('true')

  await button.trigger('click')
  await flushPromises()
  expect(button.attributes('aria-expanded')).toBe('true')
  expect(button.attributes('data-state')).toBe('open')
  expect(button.attributes('aria-controls')).toBe(view.get('ol').element.parentElement?.id)
  expect(button.text()).toBe('Manual API token setup')
  await button.trigger('click')
  await flushPromises()
  expect(button.attributes('aria-expanded')).toBe('false')
  expect(view.find('ol').exists()).toBe(false)
})

test('an expanded property fold keeps its fields and never submits the surrounding form', async () => {
  const form = document.createElement('form')
  document.body.append(form)
  const submit = vi.fn((event: Event) => {
    event.preventDefault()
  })
  form.addEventListener('submit', submit)
  const view = mount(PropertyFold, {
    attachTo: form,
    props: { fold: true, open: true },
    slots: { default: '<input value="keep">' },
  })
  try {
    const button = view.get('button')
    expect(button.attributes('aria-expanded')).toBe('true')
    expect(button.attributes('data-variant')).toBe('link')
    expect(button.text()).toBe('Tests and parallel')
    const field = view.get('input').element
    await button.trigger('click')
    await flushPromises()
    expect(button.attributes('aria-expanded')).toBe('false')
    expect(view.get('input').element).toBe(field)
    await button.trigger('click')
    expect(submit).not.toHaveBeenCalled()
  } finally {
    view.unmount()
    form.remove()
  }
})
