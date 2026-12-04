import { afterEach, describe, expect, test, vi } from 'vitest'
import { present } from '../../support/present'
import { flushPromises } from '@vue/test-utils'
import { json, links, pageAt } from '../../support/factoryPage'
import FactoryBenchmarksPage from '@/pages/FactoryBenchmarksPage.vue'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('Replacement for the legacy benchmark placeholder', () => {
  describe('the_page_makes_no_request_and_says_benchmarks_arrive_with_the_evals_additions', () => {
    test('reads the selected range and shows an empty benchmark history', async () => {
      const { wrapper, sent } = await pageAt(
        FactoryBenchmarksPage,
        '/analytics/benchmarks?range=24h',
        () => json({ items: [], next_cursor: null }),
      )
      expect(wrapper.text()).toContain('No completed benchmarks in this range.')
      expect(sent).toHaveLength(1)
      expect(wrapper.find('nav[aria-label="Range"]').exists()).toBe(true)
    })
  })
})

test('loads older results using the same range and separates revisions', async () => {
  const urls: URL[] = []
  const { wrapper } = await pageAt(FactoryBenchmarksPage, '/analytics/benchmarks', (url) => {
    const request = new URL(url, 'http://localhost')
    urls.push(request)
    const older = request.searchParams.has('cursor')
    return json({
      items: [
        {
          id: older ? 1 : 2,
          repository: 'sample',
          set_name: 'smoke',
          recorded_at: '2026-11-09T12:00:00Z',
          kind: 'build',
          runs: 2,
          cost: 0,
          pass_at_1: 0.5,
          pass_at_k: 1,
          setup: { stage: 'build', model: 'sample-model' },
          benchmark: { revision: older ? 'first' : 'second', runner: 'ci', k: 2 },
        },
      ],
      next_cursor: older ? null : 2,
    })
  })
  const more = wrapper.findAll('button').find((button) => button.text() === 'Load more results')
  expect(more).toBeDefined()
  await present(more, 'load more button').trigger('click')
  await flushPromises()
  expect(urls[1]?.searchParams.get('cursor')).toBe('2')
  expect(urls[1]?.searchParams.get('to')).toBe(urls[0]?.searchParams.get('to'))
  expect(wrapper.findAll('table')).toHaveLength(2)
  expect(wrapper.text()).toContain('Pass@2 100%')
})

const emptyPage = () =>
  pageAt(FactoryBenchmarksPage, '/analytics/benchmarks', () =>
    json({ items: [], next_cursor: null }),
  )

test('the_header_switch_marks_this_page_current', async () => {
  await emptyPage()
  expect(links('Analytics pages').find((link) => link.current === 'page')?.text).toBe('Benchmarks')
})

test('the_card_heading_does_not_repeat_the_page_title', async () => {
  await emptyPage()
  expect(document.getElementById('benchmarks-heading')?.textContent.trim()).toBe('Results')
})

describe('Replacement for the legacy unranged toolbar', () => {
  describe('the_toolbar_keeps_its_row_and_says_the_page_reads_no_range', () => {
    test('the toolbar shows the selected analytics range', async () => {
      await emptyPage()
      expect(links('Range').find((link) => link.current === 'page')?.text).toBe('7 days')
    })
  })
})
