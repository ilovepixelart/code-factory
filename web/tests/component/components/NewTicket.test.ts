import '../../support/select-fields'
// CF-364: the new ticket dialog opens blank on the first repository, its description follows the
// type's template until the person writes in it, and Create sends every field, closing only once
// the board took it (docs/ui.md, Frontend rules).

import { PRIMARY } from '../../support/button'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, test, vi } from 'vitest'
import { clear, notice } from '@/lib/notice'
import { answer, memoryRouter, spiedBoard, stubFetch } from '../../support/board'
import { present } from '../../support/present'
import { INLINE, INLINE_LINKS, escape, isOpen, named, openMenu } from '../../support/overlay'
import NewTicket from '@/components/NewTicket.vue'
import { addTag, tagsOf, validated } from '../../support/form'

enableAutoUnmount(afterEach)

const TEMPLATES: Record<string, string> = {
  feature: '## Why\n',
  bug: '## Steps\n',
  refactor: '## Shape\n',
  docs: '## What is wrong now\n',
}

function board(
  repositories: string[] = ['sample', 'second'],
  create: () => Response | Promise<Response> = () => answer({ repository: 'sample', id: 'CF-9' }),
  template: (type: string) => Response | Promise<Response> = (type) =>
    answer({ text: TEMPLATES[type] }),
) {
  return stubFetch((url, init) => {
    if (init?.method === 'POST') return create()
    if (url === '/api/projects') return answer(repositories)
    return template(url.split('/').at(-1) ?? '')
  })
}

type Open = (preset?: { repository?: string; parent?: string }) => Promise<void>

async function opened(preset?: Parameters<Open>[0]) {
  const { live, provide } = spiedBoard()
  const wrapper = mount(NewTicket, {
    global: { provide, stubs: INLINE_LINKS },
    attachTo: document.body,
  })
  await (wrapper.vm as unknown as { open: Open }).open(preset)
  await flushPromises()
  return { wrapper, live }
}

async function reopen(wrapper: VueWrapper, preset?: { repository?: string; parent?: string }) {
  await (wrapper.vm as unknown as { open: Open }).open(preset)
  await flushPromises()
}

async function chooseProjects(wrapper: VueWrapper, ...names: string[]) {
  await openMenu(wrapper, '#new-repository')
  for (const name of names) {
    await wrapper
      .findAll('[role=option]')
      .find((o) => o.text() === name)
      ?.trigger('click')
    await flushPromises()
  }
  await wrapper.get('[aria-label="Search repositories"]').trigger('keydown', { key: 'Escape' })
  await flushPromises()
}

const valueOf = (wrapper: VueWrapper, selector: string) =>
  (wrapper.get(selector).element as HTMLInputElement).value

afterEach(() => {
  localStorage.removeItem('codeFactoryLastRepository')
  vi.unstubAllGlobals()
  clear()
  document.body.innerHTML = ''
})

describe('opening the dialog', () => {
  // CF-571: a read the board does not answer leaves no unhandled failure behind.
  test('opening_while_the_board_does_not_answer_still_opens_the_form', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))),
    )
    const { provide } = spiedBoard()
    const wrapper = mount(NewTicket, {
      global: { provide, stubs: INLINE_LINKS },
      attachTo: document.body,
    })

    const opening = await (wrapper.vm as unknown as { open: () => Promise<void> }).open().then(
      () => 'opened',
      () => 'failed',
    )
    await flushPromises()

    expect([opening, isOpen(wrapper)]).toEqual(['opened', true])
  })

  // CF-1201-R2: the stage is the board's to set from the evidence, so the form offers none.
  test('the_form_offers_no_stage', async () => {
    board()
    const { wrapper } = await opened()

    expect(wrapper.find('select[name="stage"]').exists()).toBe(false)
    wrapper.unmount()
  })

  test('opening_lists_the_repositories_and_picks_the_first', async () => {
    board()
    const { wrapper } = await opened()

    expect(isOpen(wrapper)).toBe(true)
    await openMenu(wrapper, '#new-repository')
    expect(wrapper.findAll('[role=option]').map((o) => o.text())).toEqual(['sample', 'second'])
    expect(valueOf(wrapper, '#new-repository')).toBe('sample')
  })

  // CF-817-R1: opened for a parent, the form holds its id and chooses its repository.
  test('opening_for_a_parent_fills_parent_and_repository', async () => {
    board()
    const { provide } = spiedBoard()
    const wrapper = mount(NewTicket, {
      global: { provide, stubs: INLINE_LINKS },
      attachTo: document.body,
    })
    const open = (wrapper.vm as unknown as { open: (preset?: object) => Promise<void> }).open

    await open({ repository: 'second', parent: 'CF-7' })
    await flushPromises()

    expect([valueOf(wrapper, '#new-repository'), valueOf(wrapper, '#new-parent')]).toEqual([
      'second',
      'CF-7',
    ])
  })

  test('the_description_starts_as_the_template_of_the_default_type', async () => {
    const sent = board()
    const { wrapper } = await opened()

    expect(sent.map((s) => s.url)).toContain('/api/repositories/sample/templates/feature')
    expect(valueOf(wrapper, '#new-description')).toBe('## Why\n')
  })

  test('no_template_is_read_while_no_repository_is_chosen', async () => {
    const sent = board()
    const { wrapper } = await opened()

    await (wrapper.vm as unknown as { open: () => Promise<void> }).open()
    await flushPromises()

    expect(sent.map((s) => s.url).filter((url) => url.includes('/templates/'))).toEqual([
      '/api/repositories/sample/templates/feature',
      '/api/repositories/sample/templates/feature',
    ])
  })

  test('opening_again_starts_blank', async () => {
    board()
    const { wrapper } = await opened()
    await wrapper.get('input[name="title"]').setValue('Half typed')
    await addTag(wrapper.get('#new-labels'), 'ui')

    await (wrapper.vm as unknown as { open: () => Promise<void> }).open()
    await flushPromises()

    expect(valueOf(wrapper, 'input[name="title"]')).toBe('')
    expect(tagsOf(wrapper.get('#new-labels'))).toEqual([])
  })
})

describe('the description template', () => {
  // CF-822-R4: docs is offered as a type, and choosing it fills the docs template.
  test('the_form_offers_a_docs_type_and_fills_its_template', async () => {
    board()
    const { wrapper } = await opened()

    await wrapper.get('#new-type').setValue('docs')
    await flushPromises()

    expect(wrapper.findAll('#new-type option').map((o) => o.text())).toContain('Docs')
    expect(valueOf(wrapper, '#new-description')).toBe('## What is wrong now\n')
  })

  test('a_new_type_brings_its_template_while_the_description_is_untouched', async () => {
    board()
    const { wrapper } = await opened()

    await wrapper.get('#new-type').setValue('bug')
    await flushPromises()

    expect(valueOf(wrapper, '#new-description')).toBe('## Steps\n')
  })

  test('a_written_description_stays_when_the_type_changes', async () => {
    board()
    const { wrapper } = await opened()

    await wrapper.get('#new-description').setValue('My own words')
    await wrapper.get('#new-type').setValue('bug')
    await flushPromises()

    expect(valueOf(wrapper, '#new-description')).toBe('My own words')
  })

  test('a_template_arriving_for_a_type_no_longer_chosen_is_dropped', async () => {
    let late: (response: Response) => void = () => undefined
    board(undefined, undefined, (type) =>
      type === 'bug'
        ? new Promise<Response>((resolve) => (late = resolve))
        : answer({ text: TEMPLATES[type] }),
    )
    const { wrapper } = await opened()

    await wrapper.get('#new-type').setValue('bug')
    await wrapper.get('#new-type').setValue('refactor')
    await flushPromises()
    late(answer({ text: TEMPLATES.bug }))
    await flushPromises()

    expect(valueOf(wrapper, '#new-description')).toBe('## Shape\n')
  })
})

describe('creating the ticket', () => {
  test.each(['', '   '])(
    'an_empty_title_%j_is_refused_in_the_page_and_nothing_is_sent',
    async (typed) => {
      const sent = board()
      const { wrapper, live } = await opened()

      await wrapper.get('input[name="title"]').setValue(typed)
      await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
      await validated()

      const field = wrapper.get('input[name="title"]')
      const refusal = wrapper.get('[role="alert"]')
      expect(refusal.text()).toBe('Give the ticket a title')
      expect(field.attributes('aria-invalid')).toBe('true')
      expect(field.attributes('aria-describedby')).toContain(refusal.attributes('id'))
      expect(wrapper.get('form').attributes('novalidate')).toBeDefined()
      expect(field.attributes('aria-required')).toBe('true')
      expect(document.activeElement).toBe(field.element)
      expect(sent.filter((s) => s.method === 'POST')).toEqual([])
      expect(live.refresh).not.toHaveBeenCalled()
      expect(isOpen(wrapper)).toBe(true)
    },
  )

  test('the_title_refusal_goes_once_a_title_is_typed', async () => {
    board()
    const { wrapper } = await opened()
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)

    await wrapper.get('input[name="title"]').setValue('Fix')
    await validated()

    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('input[name="title"]').attributes('aria-invalid')).toBeUndefined()
  })

  test('create_sends_every_field_and_closes_the_dialog', async () => {
    const sent = board()
    const { wrapper, live } = await opened()

    await wrapper.get('input[name="title"]').setValue('Fix the login')
    await wrapper.get('#new-priority').setValue('high')
    await wrapper.get('#new-source').setValue('https://example.atlassian.net/browse/DEMO-42')
    await addTag(wrapper.get('#new-labels'), 'ui')
    await addTag(wrapper.get('#new-labels'), 'auth')
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()

    expect(sent.filter((s) => s.method === 'POST')).toEqual([
      {
        method: 'POST',
        url: '/api/tickets',
        body: {
          repository: 'sample',
          title: 'Fix the login',
          description: '## Why\n',
          type: 'feature',
          priority: 'high',
          due: '',
          labels: 'ui, auth',
          assignee: '',
          blocked: '',
          parent: '',
          blocked_by: '',
          budget: '',
          branch: '',
          tests: '',
          e2e: '',
          pages: '',
          caused_by: '',
          parallel: '',
          source: 'https://example.atlassian.net/browse/DEMO-42',
        },
      },
    ])
    expect(isOpen(wrapper)).toBe(false)
    expect(live.refresh).toHaveBeenCalledTimes(1)
  })

  // CF-810-R3: the links, budget and patterns an edit sets go out with Create.
  test('create_sends_the_links_budget_and_patterns', async () => {
    const sent = board()
    const { wrapper } = await opened()

    const fields = ['#new-parent', '#new-blocked_by', '#new-budget', '#new-tests', '#new-e2e']
    expect(fields.filter((field) => !wrapper.find(field).exists())).toEqual([])
    await wrapper.get('input[name="title"]').setValue('Child')
    await wrapper.get('#new-parent').setValue('CF-1')
    await wrapper.get('#new-blocked_by').setValue('CF-2, CF-3')
    await wrapper.get('#new-budget').setValue('5')
    await wrapper.get('#new-tests').setValue('tests/a.rs')
    await wrapper.get('#new-e2e').setValue('web/e2e/a.spec.ts')
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()

    const body = sent.find((s) => s.method === 'POST')?.body as Record<string, string>
    expect([body.parent, body.blocked_by, body.budget, body.tests, body.e2e]).toEqual([
      'CF-1',
      'CF-2, CF-3',
      '5',
      'tests/a.rs',
      'web/e2e/a.spec.ts',
    ])
  })

  test('a_refused_ticket_keeps_the_dialog_open_and_shows_why', async () => {
    board(undefined, () => answer({ detail: 'a title is required' }, 400))
    const { wrapper } = await opened()

    await wrapper.get('input[name="title"]').setValue('Fix')
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()

    expect(isOpen(wrapper)).toBe(true)
    expect(wrapper.get('form [role="alert"]').text()).toBe('a title is required')
  })

  test('create_is_disabled_while_the_ticket_is_sent', async () => {
    let reply: (response: Response) => void = () => undefined
    board(undefined, () => new Promise<Response>((resolve) => (reply = resolve)))
    const { wrapper } = await opened()
    const create = () =>
      wrapper.get(`form[aria-label="New ticket"] button[type="submit"]:is(${PRIMARY})`)

    await wrapper.get('input[name="title"]').setValue('Fix')
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()
    const during = create().attributes('disabled')
    // A refusal keeps the sheet open, so the button is there to read once the answer came.
    reply(answer({ detail: 'Refused' }, 409))
    await flushPromises()

    expect(during).toBeDefined()
    expect(create().attributes('disabled')).toBeUndefined()
  })

  test('close_and_cancel_close_the_dialog_without_a_ticket', async () => {
    const sent = board()
    const { wrapper } = await opened()

    await named(wrapper, 'Close').trigger('click')
    const afterClose = isOpen(wrapper)
    await (wrapper.vm as unknown as { open: () => Promise<void> }).open()
    await flushPromises()
    await present(
      wrapper.findAll('button').find((b) => b.text() === 'Cancel'),
      'Cancel',
    ).trigger('click')

    expect(afterClose).toBe(false)
    expect(isOpen(wrapper)).toBe(false)
    expect(sent.filter((s) => s.method === 'POST')).toEqual([])
  })
})

describe('the notice after a create', () => {
  test('a_created_ticket_is_announced_with_its_id', async () => {
    board(undefined, () => answer({ repository: 'sample', id: 'CF-5' }))
    const { wrapper } = await opened()

    await wrapper.get('input[name="title"]').setValue('Fix')
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()

    expect([notice.text, notice.error, notice.undo]).toEqual(['Created CF-5', false, null])
  })

  test('a_child_ticket_replaces_the_earlier_notice_with_its_own', async () => {
    board(undefined, () => answer({ repository: 'second', id: 'CF-12' }))
    const { wrapper } = await opened()
    notice.text = 'Moved CF-1 to BRD'
    await reopen(wrapper, { repository: 'second', parent: 'CF-7' })

    await wrapper.get('input[name="title"]').setValue('Child')
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()

    expect(notice.text).toBe('Created CF-12')
  })
})

describe('the draft', () => {
  async function typed() {
    board()
    const { wrapper } = await opened()
    await wrapper.get('input[name="title"]').setValue('Half typed')
    await wrapper.get('#new-description').setValue('My own words')
    return wrapper
  }
  const fields = (wrapper: VueWrapper) => [
    valueOf(wrapper, 'input[name="title"]'),
    valueOf(wrapper, '#new-description'),
  ]

  test('a_dismissed_dialog_reopens_with_the_typed_text', async () => {
    const wrapper = await typed()

    await escape(wrapper)
    await reopen(wrapper)

    expect(fields(wrapper)).toEqual(['Half typed', 'My own words'])
    expect(isOpen(wrapper)).toBe(true)
  })

  test('the_header_close_keeps_the_draft', async () => {
    const wrapper = await typed()

    await named(wrapper, 'Close').trigger('click')
    await reopen(wrapper)

    expect(fields(wrapper)).toEqual(['Half typed', 'My own words'])
  })

  test('a_kept_draft_keeps_its_repository_and_is_not_overwritten_by_the_template', async () => {
    board()
    const { wrapper } = await opened()
    await chooseProjects(wrapper, 'second', 'sample')
    await wrapper.get('#new-description').setValue('My own words')
    await flushPromises()

    await escape(wrapper)
    await reopen(wrapper)

    expect([valueOf(wrapper, '#new-repository'), valueOf(wrapper, '#new-description')]).toEqual([
      'second',
      'My own words',
    ])
  })

  test('a_created_ticket_leaves_a_blank_form', async () => {
    const wrapper = await typed()

    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()
    await reopen(wrapper)

    expect(fields(wrapper)).toEqual(['', '## Why\n'])
  })

  test('cancel_discards_the_draft', async () => {
    const wrapper = await typed()

    await present(
      wrapper.findAll('button').find((b) => b.text() === 'Cancel'),
      'Cancel',
    ).trigger('click')
    await reopen(wrapper)

    expect(fields(wrapper)).toEqual(['', '## Why\n'])
  })

  test('a_child_opened_after_a_plain_draft_starts_blank_with_its_parent', async () => {
    const wrapper = await typed()

    await escape(wrapper)
    await reopen(wrapper, { repository: 'second', parent: 'CF-7' })

    expect([...fields(wrapper), valueOf(wrapper, '#new-parent')]).toEqual(['', '## Why\n', 'CF-7'])
  })

  test('a_child_of_another_ticket_starts_blank', async () => {
    board()
    const { wrapper } = await opened({ parent: 'CF-7' })
    await wrapper.get('input[name="title"]').setValue('Child of 7')
    await escape(wrapper)

    await reopen(wrapper, { parent: 'CF-8' })

    expect([valueOf(wrapper, 'input[name="title"]'), valueOf(wrapper, '#new-parent')]).toEqual([
      '',
      'CF-8',
    ])
  })

  test('a_child_draft_is_kept_for_the_same_parent', async () => {
    board()
    const { wrapper } = await opened()
    await reopen(wrapper, { parent: 'CF-7' })
    await wrapper.get('input[name="title"]').setValue('Child of 7')
    await escape(wrapper)

    await reopen(wrapper, { parent: 'CF-7' })

    expect(valueOf(wrapper, 'input[name="title"]')).toBe('Child of 7')
  })

  test('the_title_refusal_is_cleared_on_open', async () => {
    board()
    const { wrapper } = await opened()
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()
    await escape(wrapper)

    await reopen(wrapper)

    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })
})

// The audit's New ticket: only what a ticket needs shows, the repository is the last one used, and
// a created ticket can be opened from its notice and is brought into view on the board.
describe('a lighter new ticket', () => {
  afterEach(() => {
    localStorage.clear()
  })

  test('where_it_goes_and_what_it_is_show_with_the_rest_folded', async () => {
    board()
    const { wrapper } = await opened()
    const fold = wrapper.get('[aria-label="More properties"]')
    const outFront = ['repository', 'type', 'priority', 'labels'].map(
      (key) => wrapper.find(`#new-${key}`).exists() && !fold.find(`#new-${key}`).exists(),
    )

    expect({
      outFront,
      folded: fold.attributes('data-state'),
      dueInFold: fold.find('#new-due').exists(),
    }).toEqual({ outFront: [true, true, true, true], folded: 'closed', dueInFold: true })
  })

  test('the_repository_of_the_last_ticket_is_chosen_next_time', async () => {
    board(undefined, () => answer({ repository: 'second', id: 'CF-9' }))
    const first = await opened()
    await chooseProjects(first.wrapper, 'second', 'sample')
    await first.wrapper.get('input[name="title"]').setValue('Fix')
    await first.wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()
    first.wrapper.unmount()

    const { wrapper } = await opened()

    expect(valueOf(wrapper, '#new-repository')).toBe('second')
  })

  test('a_created_ticket_can_be_opened_from_its_notice_and_is_scrolled_into_view', async () => {
    board(undefined, () => answer({ repository: 'sample', id: 'CF-5' }))
    const card = document.createElement('li')
    card.dataset.ticket = 'CF-5'
    const scrolled = vi.fn()
    card.scrollIntoView = scrolled
    document.body.append(card)
    const { wrapper } = await opened()

    await wrapper.get('input[name="title"]').setValue('Fix')
    await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
    await validated()

    expect([notice.text, notice.follow?.label]).toEqual(['Created CF-5', 'Open CF-5'])
    expect(scrolled).toHaveBeenCalled()
  })
})

test('track another checkout and keep the in-progress ticket', async () => {
  const projects = ['sample']
  const sent = stubFetch((url) =>
    url === '/api/projects' ? answer(projects) : answer({ text: '' }),
  )
  const { wrapper } = await opened()
  await wrapper.get('#new-title').setValue('Keep my draft')
  projects.push('frontend')
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  await chooseProjects(wrapper, 'frontend', 'sample')
  expect(valueOf(wrapper, '#new-title')).toBe('Keep my draft')
  expect(valueOf(wrapper, '#new-repository')).toBe('frontend')
  expect(sent.filter((r) => r.method === 'POST')).toHaveLength(0)
})

test('returning from Projects refreshes choices without losing the draft', async () => {
  const projects: string[] = []
  stubFetch((url) => (url === '/api/projects' ? answer(projects) : answer({ text: '' })))
  const { wrapper } = await opened()
  await wrapper.get('#new-title').setValue('Keep my draft')
  expect(wrapper.get('a[href="/repositories"]').text()).toBe('Add repository')
  expect(wrapper.find('label[for="new-repository"]').exists()).toBe(false)
  projects.push('frontend')
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(valueOf(wrapper, '#new-title')).toBe('Keep my draft')
  expect(valueOf(wrapper, '#new-repository')).toBe('frontend')
  expect(wrapper.find('a[href="/repositories"]').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('Track repository')
})

test.each(['in Trash', 'archived'])(
  'the owner can explicitly replace a Jira ticket %s',
  async (state) => {
    let attempts = 0
    board(undefined, () =>
      ++attempts === 1
        ? answer({ detail: `CF-3 is ${state}. Restore it or create a fresh ticket.` }, 409)
        : answer({ id: 'CF-4' }),
    )
    const { wrapper } = await opened()
    await wrapper.get('input[name="title"]').setValue('Fresh')
    await wrapper.get('#new-source').setValue('https://example.atlassian.net/browse/SI-965')
    await wrapper.get('form').trigger('submit')
    await validated()
    expect(wrapper.text()).toContain('Restore CF-3')
    const replace = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Create fresh ticket')
    expect(replace).toBeDefined()
    await replace?.trigger('click')
    await validated()
    expect(fetch).toHaveBeenLastCalledWith(
      '/api/tickets',
      expect.objectContaining({
        body: expect.stringContaining('"source_action":"replace"') as string,
      }),
    )
    expect(isOpen(wrapper)).toBe(false)
  },
)

test('filtering projects keeps the primary selection and permits adding another', async () => {
  board()
  const { wrapper } = await opened({ repository: 'sample' })
  await openMenu(wrapper, '#new-repository')
  const search = wrapper.get('[aria-label="Search repositories"]')
  await search.setValue('eco')
  await flushPromises()
  expect(wrapper.findAll('[role=option]').map((row) => row.text())).toEqual(['second'])
  await wrapper.get('[role=option]').trigger('click')
  await flushPromises()
  expect(wrapper.get('#new-repository').attributes('aria-describedby')).toBe(
    'new-repository-selection',
  )
  expect(wrapper.get('#new-repository-selection').text()).toBe('sample, second')
  expect(search.attributes('aria-expanded')).toBe('true')
})

test('files a single atomic request for selected repositories', async () => {
  const sent = board()
  const { wrapper } = await opened({ repository: 'sample' })
  await wrapper.get('input[name="title"]').setValue('Update totals')
  await chooseProjects(wrapper, 'second')
  await wrapper.get('[aria-label="Primary first"]').trigger('click')
  await wrapper.get('[aria-label="Scope for second"]').setValue('Update the form')
  await wrapper.get('form[aria-label="New ticket"]').trigger('submit')
  await validated()
  expect(sent.filter((s) => s.method === 'POST')).toEqual([
    {
      method: 'POST',
      url: '/api/ticket-groups',
      body: expect.objectContaining({
        title: 'Update totals',
        repositories: ['sample', 'second'],
        primary_first: true,
        scopes: { second: 'Update the form' },
      }),
    },
  ])
})

test('a group read error keeps manual repository selection available', async () => {
  board()
  const { wrapper } = await opened({ repository: 'sample' })
  stubFetch(() => answer({ detail: 'Saved groups unavailable' }, 503))
  await named(wrapper, 'Saved repository groups').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('Saved groups unavailable')
  await chooseProjects(wrapper, 'second')
  expect(wrapper.find('[aria-label="Scope for second"]').exists()).toBe(true)
})

test('a failed repository lookup is retryable and keeps the ticket draft', async () => {
  let reads = 0
  const calls = stubFetch((url) => {
    if (url === '/api/projects')
      return ++reads === 1 ? answer({ detail: 'Unavailable' }, 503) : answer(['web', 'api'])
    if (url === '/api/repositories') return answer(['historical'])
    return answer({ text: '' })
  })
  const { wrapper } = await opened({ repository: 'api' })
  await wrapper.get('#new-title').setValue('Keep the title')
  await wrapper.get('#new-description').setValue('Keep the description')
  expect(wrapper.get('[role=alert]').text()).toContain('Could not load repositories')
  expect(wrapper.find('a[href="/repositories"]').exists()).toBe(false)
  expect(named(wrapper, 'Create ticket').attributes('disabled')).toBeDefined()
  await wrapper.get('form').trigger('submit')
  await validated()
  await named(wrapper, 'Read again').trigger('click')
  await flushPromises()
  expect(valueOf(wrapper, '#new-repository')).toBe('api')
  expect(valueOf(wrapper, '#new-title')).toBe('Keep the title')
  expect(valueOf(wrapper, '#new-description')).toBe('Keep the description')
  expect(calls.some((c) => c.url === '/api/repositories' || c.method === 'POST')).toBe(false)
})

test('a legacy server can list repositories when the registry endpoint does not exist', async () => {
  const calls = stubFetch((url) => {
    if (url === '/api/projects') return answer({}, 404)
    return url === '/api/repositories' ? answer(['legacy']) : answer({ text: '' })
  })
  const { wrapper } = await opened()
  expect(valueOf(wrapper, '#new-repository')).toBe('legacy')
  expect(calls.filter((c) => c.url === '/api/repositories')).toHaveLength(1)
})

test('a delayed list never looks like an empty workspace and a malformed list offers a retry', async () => {
  const pending: ((response: Response) => void)[] = []
  stubFetch(() => new Promise<Response>((resolve) => pending.push(resolve)))
  const { provide } = spiedBoard()
  const wrapper = mount(NewTicket, {
    global: { provide, stubs: INLINE_LINKS },
    attachTo: document.body,
  })
  const ready = (wrapper.vm as unknown as { open: Open }).open()
  await flushPromises()
  expect(wrapper.text()).toContain('Loading repositories')
  expect(wrapper.find('a[href="/repositories"]').exists()).toBe(false)
  pending[0]?.(answer([null]))
  await ready
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('Could not load repositories')
  expect(wrapper.find('a[href="/repositories"]').exists()).toBe(false)
})

test('a pending create ignores repeated submits and prevents accidental dismissal', async () => {
  const pending: ((response: Response) => void)[] = []
  const sent = board(undefined, () => new Promise<Response>((resolve) => pending.push(resolve)))
  const { wrapper } = await opened()
  await wrapper.get('#new-title').setValue('Just once')
  const form = wrapper.get('form')
  await form.trigger('submit')
  await validated()
  expect(named(wrapper, 'Cancel').attributes('disabled')).toBeDefined()
  await form.trigger('submit')
  await validated()
  // Real keydown events are cancelable. The shared escape helper sends a non-cancelable event.
  form.element.dispatchEvent(
    new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
  )
  await flushPromises()
  expect(isOpen(wrapper)).toBe(true)
  expect(sent.filter((c) => c.method === 'POST')).toHaveLength(1)
  pending[0]?.(answer({ detail: 'Try another title' }, 400))
  await flushPromises()
  expect(wrapper.get('[data-slot="dialog-footer"] [role="alert"]').text()).toContain(
    'Try another title',
  )
  expect(valueOf(wrapper, '#new-title')).toBe('Just once')
})

test('a successful create followed by a failed board read closes the draft and keeps the ticket link', async () => {
  const calls = board()
  const { wrapper, live } = await opened()
  vi.mocked(live.refresh).mockRejectedValueOnce(new Error('Offline'))
  await wrapper.get('#new-title').setValue('Keep the receipt')
  await wrapper.get('form').trigger('submit')
  await validated()
  expect(isOpen(wrapper)).toBe(false)
  expect(notice.follow?.label).toBe('Open CF-9')
  expect(notice.text).toContain('Created CF-9')
  expect(notice.text).toContain('refresh')
  expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
})

test('a shortcut for a missing repository never substitutes the first registered one', async () => {
  const calls = board(['web'])
  const { wrapper } = await opened({ repository: 'api' })
  expect(wrapper.get('[role=alert]').text()).toContain('Unavailable repositories • api')
  expect(calls.some((call) => call.url.includes('/api/repositories/api/'))).toBe(false)
  await wrapper.get('#new-title').setValue('Wrong destination')
  await wrapper.get('form').trigger('submit')
  await validated()
  expect(calls.some((c) => c.method === 'POST')).toBe(false)
  await named(wrapper, 'Remove unavailable').trigger('click')
  await chooseProjects(wrapper, 'web')
  expect(valueOf(wrapper, '#new-repository')).toBe('web')
})

test('an unavailable primary requires explicit removal and keeps the other selections and scopes', async () => {
  const listed = ['api', 'web', 'docs']
  const calls = board(listed)
  const { wrapper } = await opened({ repository: 'api' })
  await wrapper.get('#new-title').setValue('Group')
  await chooseProjects(wrapper, 'web', 'docs')
  await wrapper.get('[aria-label="Scope for web"]').setValue('Update the form')
  listed.shift()
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('api')
  expect(named(wrapper, 'Create 3 tickets').attributes('disabled')).toBeDefined()
  await wrapper.get('form').trigger('submit')
  await validated()
  expect(calls.some((c) => c.method === 'POST')).toBe(false)
  await named(wrapper, 'Remove unavailable').trigger('click')
  await flushPromises()
  expect(valueOf(wrapper, '#new-repository')).toBe('web')
  expect(wrapper.get('#new-repository-selection').text()).toBe('web, docs')
  expect(valueOf(wrapper, '[aria-label="Scope for web"]')).toBe('Update the form')
  await named(wrapper, 'Create 2 tickets').trigger('click')
  await validated()
  expect(calls.filter((c) => c.method === 'POST')).toEqual([
    expect.objectContaining({
      url: '/api/ticket-groups',
      body: expect.objectContaining({
        repositories: ['web', 'docs'],
        scopes: { web: 'Update the form' },
      }),
    }),
  ])
})

test('a failed focus refresh cannot retarget a saved draft to the first remaining repository', async () => {
  let result = answer(['old'])
  const sent = stubFetch((url) => (url === '/api/projects' ? result : answer({ text: '' })))
  const { wrapper } = await opened()
  await wrapper.get('#new-title').setValue('Unfinished')
  result = answer({ detail: 'Permission denied' }, 403)
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(valueOf(wrapper, '#new-repository')).toBe('old')
  expect(named(wrapper, 'Create ticket').attributes('disabled')).toBeDefined()
  expect(sent.map((c) => c.url)).not.toContain('/api/repositories')
  result = answer(['another'])
  await named(wrapper, 'Read again').trigger('click')
  await flushPromises()
  await named(wrapper, 'Remove unavailable').trigger('click')
  expect(valueOf(wrapper, '#new-repository')).toBe('')
  expect(named(wrapper, 'Create ticket').attributes('disabled')).toBeDefined()
  expect(valueOf(wrapper, '#new-title')).toBe('Unfinished')
})

test('an active Jira conflict offers the link to the existing ticket in the footer', async () => {
  board(undefined, () => answer({ detail: 'CF-3 is active and already owns this link.' }, 409))
  const { wrapper } = await opened()
  await wrapper.get('#new-title').setValue('Same issue')
  await wrapper.get('form').trigger('submit')
  await validated()
  const link = wrapper.get('[data-slot="dialog-footer"] a')
  expect(link.text()).toBe('Open CF-3')
  expect(link.attributes('href')).toContain('sample/CF-3')
  await wrapper.get('#new-source').setValue('https://example.atlassian.net/browse/SI-100')
  await flushPromises()
  expect(wrapper.find('[data-slot="dialog-footer"] a').exists()).toBe(false)
})

test('the setup disclosure follows the primary and the selected group without writing', async () => {
  const calls = board()
  const { provide } = spiedBoard()
  const wrapper = mount(NewTicket, {
    global: {
      provide,
      stubs: {
        ...INLINE_LINKS,
        RepositorySetupCheck: {
          props: ['repository'],
          template: '<p data-target>{{repository}}</p>',
        },
      },
    },
    attachTo: document.body,
  })
  await reopen(wrapper, { repository: 'sample' })
  await chooseProjects(wrapper, 'second')
  await named(wrapper, 'Make primary').trigger('click')
  await flushPromises()
  await named(wrapper, 'Verify repository setup').trigger('click')
  await flushPromises()
  expect(wrapper.findAll('[data-target]').map((node) => node.text())).toEqual(['second', 'sample'])
  expect(calls.some((c) => c.method === 'POST')).toBe(false)
})

test('restoring an archived ticket sends the original ID and the receipt opens its route', async () => {
  let requests = 0
  const sent = board(undefined, () =>
    ++requests === 1
      ? answer({ detail: 'CF-5 is archived. Restore it or create a fresh ticket.' }, 409)
      : answer({ id: 'CF-5' }),
  )
  const { provide } = spiedBoard()
  const router = memoryRouter()
  const wrapper = mount(NewTicket, {
    global: { provide, stubs: INLINE, plugins: [router] },
    attachTo: document.body,
  })
  await reopen(wrapper)
  await wrapper.get('#new-title').setValue('Return to the original')
  await wrapper.get('form').trigger('submit')
  await validated()
  await named(wrapper, 'Restore CF-5').trigger('click')
  await validated()
  expect(sent.filter((c) => c.method === 'POST').at(-1)?.body).toMatchObject({
    source_action: 'restore',
    source_ticket: 'CF-5',
  })
  expect(notice.text).toBe('Restored CF-5')
  notice.follow?.run()
  await flushPromises()
  expect(router.currentRoute.value.fullPath).toBe('/tickets/sample/CF-5')
})
