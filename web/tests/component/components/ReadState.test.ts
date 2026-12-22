// A page being read shows the outline of its sections as Skeletons, and says what it reads to a
// screen reader; a failed read keeps its reason and Read again.

import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, test, vi } from 'vitest'
import ReadState from '@/components/ReadState.vue'

describe('a page being read', () => {
  afterEach(() => vi.useRealTimers())
  test('it_shows_skeletons_in_the_pages_shape_and_no_spinner', () => {
    const view = mount(ReadState, { props: { what: 'the archive', shape: 'table' } })

    expect(view.get('[data-read-shape]').attributes('data-read-shape')).toBe('table')
    expect(view.findAll('[data-slot="skeleton"]').length).toBeGreaterThan(1)
    expect(view.find('[data-slot="spinner"], [role="status"]').exists()).toBe(false)
  })

  test('it_says_what_it_reads_politely_while_busy', () => {
    const view = mount(ReadState, { props: { what: 'the archive' } })
    const region = view.get('[aria-live="polite"]')

    expect(region.text()).toBe('Reading the archive')
    expect(view.get('[aria-busy="true"]').find('[data-read-shape]').exists()).toBe(true)
    expect(region.element.closest('[aria-busy="true"]')).toBeNull()
  })

  test('a slow first read explains the wait without repeating an unsupported request', async () => {
    vi.useFakeTimers()
    const view = mount(ReadState, { props: { what: 'the ticket' } })
    const notice = view.get('[aria-live="polite"]')
    expect(notice.classes()).toContain('sr-only')
    await vi.advanceTimersByTimeAsync(2000)
    expect(notice.text()).toBe('Still reading the ticket…')
    expect(notice.classes()).not.toContain('sr-only')
    await vi.advanceTimersByTimeAsync(6000)
    expect(view.find('button').exists()).toBe(false)
    expect(view.emitted('retry')).toBeUndefined()
    await view.setProps({ failed: 'Access refused' })
    expect(view.get('[role="alert"]').text()).toContain('Access refused')
    expect(view.text()).not.toContain('Still reading')
    view.unmount()
  })

  test('a restartable read offers one explicit retry after eight seconds and resets on change', async () => {
    vi.useFakeTimers()
    const view = mount(ReadState, { props: { what: 'the session', restartable: true } })
    await vi.advanceTimersByTimeAsync(7999)
    expect(view.find('button').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    expect(view.emitted('retry')).toBeUndefined()
    await view.get('[data-read-again]').trigger('click')
    expect(view.emitted('retry')).toHaveLength(1)
    expect(view.find('button').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(6100)
    await view.setProps({ what: 'the board' })
    await vi.advanceTimersByTimeAsync(1900)
    expect(view.text()).toBe('Reading the board')
    view.unmount()
    expect(vi.getTimerCount()).toBe(0)
  })

  test('a_page_that_names_no_shape_reads_as_a_document', () => {
    const view = mount(ReadState, { props: { what: 'the ticket' } })

    expect(view.get('[data-read-shape]').attributes('data-read-shape')).toBe('document')
  })

  test('a_failed_read_shows_its_reason_and_read_again_without_skeletons', async () => {
    const view = mount(ReadState, {
      props: { what: 'the archive', shape: 'table', failed: 'The archive could not be read' },
    })

    await view.get('[data-read-again]').trigger('click')

    expect(view.get('[data-slot="alert"]').text()).toContain('The archive could not be read')
    expect(view.find('[data-slot="skeleton"]').exists()).toBe(false)
    expect(view.emitted('retry')).toHaveLength(1)
  })
})
