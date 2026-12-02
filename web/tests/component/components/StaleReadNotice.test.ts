import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import StaleReadNotice from '@/components/StaleReadNotice.vue'

test('a failed refresh explains the cached data and offers a retry until recovery', async () => {
  const view = mount(StaleReadNotice, { props: { reason: '' } })
  expect(view.find('button').exists()).toBe(false)

  await view.setProps({ reason: 'Connection lost' })
  expect(view.text()).toContain('Showing the last successful read')
  expect(view.text()).toContain('Connection lost')
  const retry = view.get('button')
  expect(retry.text()).toBe('Read again')
  await retry.trigger('click')
  expect(view.emitted('retry')).toEqual([[]])

  await view.setProps({ reason: '' })
  expect(view.text()).toBe('')
  expect(view.find('button').exists()).toBe(false)
})
