import { mount } from '@vue/test-utils'
import { expect, onTestFinished, test, vi } from 'vitest'
import PullsChart from '@/components/flow/PullsChart.vue'

const requests = vi.hoisted(() => vi.fn())
vi.mock('@/components/flow/PullsPlot.vue', () => {
  requests()
  throw new Error('unavailable fixture')
})

test('a quiet range skips the chart module and a missing module leaves the counts readable', async () => {
  const point = { start: 1_794_268_800, opened: 0, merged: 0, label: '9 Nov', tick: '9 Nov' }
  const view = mount(PullsChart, { props: { points: [point], weekly: false } })
  onTestFinished(() => {
    view.unmount()
  })
  await vi.dynamicImportSettled()
  expect(requests).not.toHaveBeenCalled()
  await view.setProps({ points: [{ ...point, opened: 3, merged: 2 }] })
  await vi.dynamicImportSettled()
  expect(requests).toHaveBeenCalledOnce()
  expect(view.get('dt').text()).toBe('9 Nov')
  expect(view.get('dd').text()).toBe('3 opened · 2 merged')
  expect(view.find('section[aria-label="Pull request counts"]').exists()).toBe(true)
  expect(view.get('output').text()).toContain('Chart unavailable')
  expect(view.get('section').attributes('tabindex')).toBeUndefined()
  await view.setProps({ points: [point] })
  expect(view.find('dl').exists()).toBe(false)
})
