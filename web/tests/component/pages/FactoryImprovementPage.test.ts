// The Self-improvement page lists the proposal pull requests, 20 to a page; not yet available is
// an empty state, not an error.

import { present } from '../../support/present'
import { flushPromises } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { useTeamLive } from '@/lib/teamLive'
import type { Improvements } from '@/lib/factory'
import { improvements } from '../../support/factory'
import { json, links, pageAt, words, readAgain } from '../../support/factoryPage'
import FactoryImprovementPage from '@/pages/FactoryImprovementPage.vue'

/** An improvement row's parts in order: its number, its title, its state and its age. */
const PARTS = '[data-slot="item-media"], [data-slot="item-title"], [data-slot="item-actions"] > *'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

const show = (answer: Improvements = improvements(), address = '/analytics/self-improvement') =>
  pageAt(FactoryImprovementPage, address, () => json(answer))

const many = (n: number): Improvements => {
  const [first] = improvements().items
  if (!first) throw new Error('no fixture item')
  return {
    available: true,
    items: Array.from({ length: n }, (_, i) => ({
      ...first,
      url: `${first.url}-${String(i)}`,
      number: 100 + i,
    })),
  }
}

test('the_page_asks_for_20', async () => {
  const { sent } = await show()

  expect(sent.map((s) => s.url)).toEqual(['/api/evals/improvements?limit=20'])
})

test('an_item_shows_its_number_title_state_and_age', async () => {
  await show()

  expect(document.body.textContent).toContain('25 linked failures')

  // Clock Nov 10 15:00, opened Nov 6 21:20: 3 days 17h 40m, 3.7 days.
  expect(
    [...(document.querySelector('[data-slot="item"]')?.querySelectorAll(PARTS) ?? [])].map(words),
  ).toEqual(['#21', 'Self-improvement: 25 failures', 'Open', '3.7d ago'])
})

test('the_second_page_holds_the_rest', async () => {
  const all = many(25)
  const { wrapper, sent } = await pageAt(
    FactoryImprovementPage,
    '/analytics/self-improvement',
    (url) => {
      const older = url.includes('cursor=')
      return json({
        available: true,
        items: older ? all.items.slice(20) : all.items.slice(0, 20),
        next_cursor: older ? null : all.items[19]?.url,
      })
    },
  )
  expect(document.querySelectorAll('[data-slot="item"]')).toHaveLength(20)
  const more = wrapper
    .findAll('button')
    .find((button) => button.text() === 'Load more pull requests')
  await present(more, 'load more button').trigger('click')
  await flushPromises()
  expect(
    new URL(present(sent[1], 'second page request').url, 'http://localhost').searchParams.get(
      'cursor',
    ),
  ).toBe(all.items[19]?.url)
  expect(document.querySelectorAll('[data-slot="item"]')).toHaveLength(25)
})

test('not_yet_available_says_what_it_will_be_and_is_no_error', async () => {
  await show({ available: false, items: [] })

  expect(
    ['empty-title', 'empty-description'].map((slot) =>
      document.querySelector(`[data-slot="${slot}"]`)?.textContent.trim(),
    ),
  ).toStrictEqual([
    'Self-improvement is not available yet',
    'Self-improvement groups scorer failures into one proposal pull request.',
  ])
  expect(document.querySelector('[role="alert"]')).toBeNull()
})

test('available_with_none_says_there_are_none_yet', async () => {
  await show({ available: true, items: [] })

  expect(document.body.textContent).toContain('No self-improvement pull requests yet')
})

test('the_header_switch_marks_this_page_current_and_there_is_no_range_switch', async () => {
  await show()

  expect(links('Analytics pages').map((l) => l.current)).toEqual([null, null, null, null, 'page'])
  expect(links('Range')).toEqual([])
})

test('until_the_first_answer_the_page_says_it_is_reading', async () => {
  await pageAt(
    FactoryImprovementPage,
    '/analytics/self-improvement',
    () => new Promise<Response>(() => undefined),
  )

  expect(document.body.textContent).toContain('Reading the self-improvement pull requests')
})

test('a_refused_read_shows_the_sentence_and_reads_again', async () => {
  let refuse = true
  await pageAt(FactoryImprovementPage, '/analytics/self-improvement', () =>
    refuse
      ? json({ detail: 'limit must be a whole number from 1 to 50' }, 400)
      : json(improvements()),
  )
  expect(document.querySelector('[role="alert"]')?.textContent).toContain('limit must be')

  refuse = false
  readAgain()
  await flushPromises()

  expect(document.querySelectorAll('[data-slot="item"]')).toHaveLength(1)
})

test('twenty_rows_show_on_a_page_and_the_rest_are_a_page_away', async () => {
  const page = many(20)
  await pageAt(FactoryImprovementPage, '/analytics/self-improvement', () =>
    json({ ...page, next_cursor: page.items[19]?.url }),
  )
  expect(document.querySelectorAll('[data-slot="item"]')).toHaveLength(20)
  expect(document.body.textContent).toContain('Load more pull requests')
})

test('linked evidence loads on demand, retries and links to its session', async () => {
  const proposals = many(1)
  let tries = 0
  const { sent, wrapper } = await pageAt(
    FactoryImprovementPage,
    '/analytics/self-improvement',
    (url) => {
      if (!url.includes('improvement-failures')) return json(proposals)
      tries++
      if (tries === 1) return new Response('', { status: 403 })
      return json([
        {
          scorer: 'Review',
          repository: 'sample',
          session_id: 's-17',
          at: '2026-11-07T00:00:00Z',
          evidence: 'Tests missing',
        },
      ])
    },
  )
  expect(sent).toHaveLength(1)
  await wrapper.get('[data-slot="collapsible-trigger"]').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('Could not load the linked failures')
  expect(
    new URL(present(sent[1], 'failure request').url, 'http://localhost').searchParams.get(
      'pull_url',
    ),
  ).toBe(proposals.items[0]?.url)
  await wrapper.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('Tests missing')
  expect(wrapper.get('a[href="/sessions/s-17"]').text()).toBe('Open session')
})

test('a missing linked judgement leaves no session navigation', async () => {
  const { wrapper } = await pageAt(FactoryImprovementPage, '/analytics/self-improvement', (url) =>
    url.includes('improvement-failures') ? json([]) : json(many(1)),
  )
  await wrapper.get('[data-slot="collapsible-trigger"]').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('No linked evidence available.')
  expect(wrapper.find('a[href^="/sessions/"]').exists()).toBe(false)
})

test('the live count and open evidence refresh together without reading closed panels', async () => {
  let receive: ((event: { data: string }) => void) | undefined
  vi.stubGlobal(
    'WebSocket',
    class {
      set onmessage(callback: typeof receive) {
        receive = callback
      }
      close() {
        /* The mounted shell releases its connection. */
      }
    },
  )
  const page = defineComponent(() => {
    useTeamLive(() => true)
    return () => h(FactoryImprovementPage)
  })
  const proposals = many(1)
  const item = present(proposals.items[0], 'proposal')
  item.failures = 1
  let reads = 0
  const { wrapper } = await pageAt(page, '/analytics/self-improvement', (url) => {
    if (!url.includes('improvement-failures')) return json(proposals)
    reads++
    return json(
      Array.from({ length: item.failures }, (_, index) => ({
        scorer: 'Review',
        repository: 'sample',
        session_id: 's-' + String(index),
        at: '2026-11-07T00:00:00Z',
        evidence: 'Failure ' + String(index + 1),
      })),
    )
  })
  const change = async (count: number) => {
    item.failures = count
    receive?.({ data: '{"type":"views","group":"improvements"}' })
    await flushPromises()
    expect(wrapper.text()).toContain(String(count) + ' linked failures')
  }
  try {
    const trigger = wrapper.get('[data-slot="collapsible-trigger"]')
    await trigger.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Failure 1')
    await change(2)
    expect(wrapper.text()).toContain('Failure 2')
    await trigger.trigger('click')
    await change(3)
    expect(reads).toBe(2)
  } finally {
    wrapper.unmount()
  }
})
