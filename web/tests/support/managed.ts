import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { expect } from 'vitest'
import { openMenu } from './overlay'

export async function chooseManaged(
  page: VueWrapper,
  id: '#managed-provider' | '#managed-origin',
  value: string,
) {
  if (id === '#managed-provider') {
    await page.get(id).trigger('keydown', { key: 'Enter' })
    await flushPromises()
  } else await openMenu(page, id)
  const option = page.find<HTMLElement>(`[role="option"][data-value="${value}"]`)
  expect(option.exists()).toBe(true)
  if (id === '#managed-provider') await option.trigger('keydown', { key: 'Enter' })
  else await option.trigger('click')
  await flushPromises()
}
