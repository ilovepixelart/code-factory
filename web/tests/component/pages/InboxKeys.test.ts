// The Inbox from the keyboard and in a batch: j and k move between items, a number picks that
// choice of the focused question, a accepts its recommended one, y and n allow or deny a focused
// permission, Enter opens the item's ticket; "Accept N recommended" answers every question that
// recommends a choice, after a confirm that lists what is sent and says it cannot be taken back.

import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import { ATTENTION } from '@/lib/attention'
import { SECTIONS, type Inbox, type InboxItem } from '@/lib/metrics'
import { SHORTCUTS } from '@/lib/shortcuts'
import { keys } from '@/lib/queryKeys'
import { testQueryClient } from '../../support/unstubbed-fetch'
import { answer, deferred, memoryRouter } from '../../support/board'
import InboxPage from '@/pages/InboxPage.vue'

const choice = (text: string, recommended = false) => ({
  text,
  recommended,
  reason: '',
  ticked: false,
})
const base: InboxItem = {
  since: 1_790_000_000,
  kind: 'question',
  reason: '',
  note: '',
  count: 1,
  images: [],
  ticket: { repository: 'sample', id: 'CF-1', title: 'First' },
  question: null,
  session: null,
  request: null,
}
const expiry: InboxItem = {
  ...base,
  question: {
    document: 'spec',
    index: 0,
    text: 'Do gift cards expire?',
    several: false,
    choices: [choice('Never', true), choice('After five years')],
  },
}
const order: InboxItem = {
  ...base,
  ticket: { repository: 'sample', id: 'CF-2', title: 'Second' },
  question: {
    document: 'spec',
    index: 0,
    text: 'Which is spent first?',
    several: false,
    choices: [choice('The coupon'), choice('The card', true)],
  },
}
const open: InboxItem = {
  ...base,
  ticket: { repository: 'sample', id: 'CF-3', title: 'Third' },
  question: { document: 'spec', index: 0, text: 'Anything else?', several: false, choices: [] },
}
const permission: InboxItem = {
  ...base,
  kind: 'permission',
  ticket: { repository: 'sample', id: 'CF-4', title: 'Fourth' },
  request: { id: 'r1', tool: 'Bash', summary: 'ls' },
}

interface Posted {
  path: string
  body: unknown
}

let page: VueWrapper | null = null

async function shown(
  questions: InboxItem[],
  permissions: InboxItem[] = [],
  stopped: InboxItem[] = [],
) {
  const empty = Object.fromEntries(SECTIONS.map((s) => [s, [] as InboxItem[]]))
  const next_up = stopped.length ? { section: 'stopped', index: 0 } : null
  const listed = {
    ...empty,
    questions,
    permissions,
    stopped,
    count: 1,
    latest: '',
    next_up,
  } as Inbox
  const posted: Posted[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((path: string, init?: RequestInit) => {
      if (init?.method === 'POST')
        posted.push({
          path,
          body: JSON.parse(typeof init.body === 'string' ? init.body : '{}') as unknown,
        })
      return Promise.resolve(
        new Response(JSON.stringify(init?.method === 'POST' ? {} : listed), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
    }),
  )
  const router = memoryRouter()
  await router.push('/inbox')
  const header = document.createElement('div')
  header.id = 'header-controls'
  document.body.append(header)
  page = mount(InboxPage, {
    attachTo: document.body,
    global: {
      provide: { [ATTENTION as symbol]: { refresh: () => Promise.resolve() } },
      plugins: [router],
    },
  })
  await flushPromises()
  async function update(rows: InboxItem[]) {
    listed.questions = rows
    await testQueryClient().invalidateQueries({ queryKey: keys.inbox })
    await flushPromises()
  }
  return { posted, router, update }
}

async function press(key: string): Promise<void> {
  window.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
  await flushPromises()
}

const focused = (): string =>
  document.activeElement?.closest('[data-inbox-item]')?.getAttribute('data-inbox-item') ?? ''

afterEach(() => {
  page?.unmount()
  page = null
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

test('j_and_k_move_the_focus_between_inbox_items', async () => {
  await shown([expiry, order], [permission])

  await press('j')
  const first = focused()
  await press('j')
  const second = focused()
  await press('j')
  const third = focused()
  await press('k')

  expect([first, second, third, focused()]).toEqual([
    'Do gift cards expire?',
    'Which is spent first?',
    'Allow Bash?',
    'Which is spent first?',
  ])
})

test('a_number_picks_that_choice_and_a_answers_with_the_pick_the_recommended_until_another', async () => {
  const { posted } = await shown([expiry, order])

  await press('j')
  await press('2')
  await press('a')
  await press('j')
  await press('a')

  expect(posted.map((p) => [p.path, (p.body as { choices?: string[] }).choices])).toEqual([
    ['/api/tickets/sample/CF-1/answers', ['After five years']],
    ['/api/tickets/sample/CF-2/answers', ['The card']],
  ])
})

test('y_and_n_allow_or_deny_the_focused_permission', async () => {
  const { posted } = await shown([], [permission])

  await press('j')
  await press('n')

  expect(posted.map((p) => p.path)).toEqual(['/api/permissions/r1/deny'])
})

test('keys_typed_into_a_field_are_not_inbox_keys', async () => {
  const { posted } = await shown([expiry])
  const field = document.querySelector<HTMLInputElement>('input[name="answer"]')

  field?.focus()
  field?.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true }))
  await flushPromises()

  expect(posted).toEqual([])
})

test('enter_opens_the_focused_items_ticket', async () => {
  const { router } = await shown([expiry])

  await press('j')
  await press('Enter')

  expect(router.currentRoute.value.path).toBe('/tickets/sample/CF-1')
})

test.each(['keyboard', 'pointer'])(
  'a failed launch opens its ticket by %s without starting a run',
  async (input) => {
    const launch = {
      ...base,
      ticket: { repository: 'team/a b', id: 'CF-27', title: 'Keep my settings' },
      kind: 'start_failure',
      reason: 'command unavailable',
    }
    const { posted, router } = await shown([], [], [launch])
    const row = document.querySelector('section[aria-labelledby="inbox-stopped"] [role="listitem"]')
    const action = row?.querySelector<HTMLAnchorElement>('a[data-slot="button"]')
    expect(action?.textContent.trim()).toBe('Review start options')
    expect(action?.dataset.variant).toBe('default')
    expect(action?.getAttribute('href')).toBe('/tickets/team%2Fa%20b/CF-27')
    expect(row?.querySelector('button')).toBeNull()
    if (input === 'keyboard') {
      await press('j')
      expect(document.activeElement).toBe(action)
      await press('Enter')
    } else {
      action?.click()
      await flushPromises()
    }
    expect(router.currentRoute.value.path).toBe('/tickets/team%2Fa%20b/CF-27')
    expect(posted).toEqual([])
  },
)

test('accept_recommended_lists_what_it_sends_and_answers_each_question', async () => {
  const { posted } = await shown([expiry, order, open])
  const accept = [...document.querySelectorAll('button')].find((b) =>
    b.textContent.trim().startsWith('Accept'),
  )

  accept?.click()
  await flushPromises()
  const dialog = document.querySelector('[role="alertdialog"]')?.textContent ?? ''
  const answers = document.querySelector('[role="region"][aria-label="Answers to review"]')
  const send = [...document.querySelectorAll('[role="alertdialog"] button')].find((b) =>
    b.textContent.includes('Send'),
  )
  send?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await flushPromises()

  expect({
    button: accept?.textContent.trim(),
    questions: [...(answers?.querySelectorAll('dt') ?? [])].map((dt) => dt.textContent),
    choices: [...(answers?.querySelectorAll('dd') ?? [])].map((dd) => dd.textContent),
    final: dialog.includes('cannot be undone'),
    sent: posted.map((p) => (p.body as { choices?: string[] }).choices),
  }).toEqual({
    button: 'Accept 2 recommended',
    questions: [
      expect.stringContaining('Do gift cards expire?'),
      expect.stringContaining('Which is spent first?'),
    ],
    choices: ['Never', 'The card'],
    final: true,
    sent: [['Never'], ['The card']],
  })
})

function review() {
  const accept = [...document.querySelectorAll('button')].find((button) =>
    button.textContent.trim().startsWith('Accept'),
  )
  if (!accept) throw new Error('Missing recommendations')
  accept.click()
  return accept
}

function sendButton() {
  const send = [
    ...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button'),
  ].find((button) => button.textContent.includes('Send'))
  if (!send) throw new Error('Missing send button')
  return send
}

test('a live update cannot substitute an unreviewed answer in an open confirmation', async () => {
  const { posted, update } = await shown([expiry, order])
  review()
  await flushPromises()
  if (!expiry.question) throw new Error('Missing question')
  await update([
    order,
    { ...expiry, question: { ...expiry.question, text: 'Use the new default?' } },
  ])
  const dialog = document.querySelector('[role="alertdialog"]')
  expect(dialog?.textContent).toContain('Do gift cards expire?')
  expect(dialog?.textContent).not.toContain('Use the new default?')
  expect(dialog?.textContent).toContain('Recommendations changed')
  expect(sendButton().disabled).toBe(true)
  sendButton().click()
  await flushPromises()
  expect(posted).toEqual([])
})

test('recommendations remain current when only the listing order changes', async () => {
  const { posted, update } = await shown([expiry, order])
  review()
  await flushPromises()
  await update([order, expiry])
  sendButton().click()
  await flushPromises()
  expect(posted.map((entry) => entry.body)).toMatchObject([
    { choices: ['Never'] },
    { choices: ['The card'] },
  ])
})

test('a changed recommendation while sending stops before the affected question', async () => {
  const current = [expiry, order]
  const { posted } = await shown(current)
  const first = deferred<Response>()
  const fetchMock = vi.mocked(globalThis.fetch)
  review()
  await flushPromises()
  fetchMock.mockImplementationOnce(() => first.promise)
  sendButton().click()
  await flushPromises()
  current.splice(1, 1)
  first.resolve(answer({ notice: 'Saved', undo: null }))
  await flushPromises()
  expect(posted).toEqual([])
  const attempts = fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')
  expect(attempts.map(([path]) => path)).toEqual(['/api/tickets/sample/CF-1/answers'])
  expect(page?.text()).toContain('Sent 1 of 2')
})

test('the last good list cannot be sent when a refresh fails during review', async () => {
  const { posted, update } = await shown([expiry, order])
  review()
  await flushPromises()
  vi.mocked(globalThis.fetch).mockResolvedValueOnce(answer({ detail: 'Read refused' }, 503))
  await update([expiry, order])
  expect(sendButton().disabled).toBe(true)
  expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain(
    'could not be verified',
  )
  sendButton().click()
  await flushPromises()
  expect(posted).toEqual([])
  await update([expiry, order])
  expect(sendButton().disabled).toBe(false)
})

test('leaving the Inbox while sending stops before the next recommendation', async () => {
  const { posted } = await shown([expiry, order])
  const first = deferred<Response>()
  const fetchMock = vi.mocked(globalThis.fetch)
  review()
  await flushPromises()
  fetchMock.mockImplementationOnce(() => first.promise)
  sendButton().click()
  await flushPromises()
  page?.unmount()
  page = null
  first.resolve(answer({ notice: 'Saved', undo: null }))
  await flushPromises()
  expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  expect(posted).toEqual([])
})

test('a refused recommendation stops the batch and keeps the refusal beside the question', async () => {
  await shown([expiry, order])
  const fetchMock = vi.mocked(globalThis.fetch)
  review()
  await flushPromises()
  fetchMock.mockResolvedValueOnce(answer({ detail: 'Choice no longer available' }, 409))
  sendButton().click()
  await flushPromises()
  expect(page?.text()).toContain('Sent 0 of 2')
  expect(page?.text()).toContain('Choice no longer available')
  expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
})

test('a single prompt can be dismissed without answering, including when all recommendations disappear', async () => {
  const { posted, update } = await shown([expiry, open])
  review()
  await flushPromises()
  expect(sendButton().textContent.trim()).toBe('Send 1 answer')
  document.querySelector<HTMLElement>('[data-slot="alert-dialog-overlay"]')?.click()
  await flushPromises()
  expect(document.querySelector('[role="alertdialog"]')).toBeNull()
  review()
  await flushPromises()
  await update([])
  expect(document.querySelector('[role="alertdialog"]')).toBeNull()
  expect(posted).toEqual([])
})

test('the_shortcut_sheet_lists_the_inbox_keys', () => {
  const keys = SHORTCUTS.map((s) => s.keys.join(' '))

  expect(keys).toEqual(expect.arrayContaining(['j k', '1 … 9', 'a', 'y n', 'enter']))
})

test('an unavailable ticket offers no answer or delete action', async () => {
  if (!expiry.question) throw new Error('Missing fixture')
  await shown([{ ...expiry, ticket: null, question: { ...expiry.question, id: 42 } }])
  if (!page) throw new Error('Inbox did not mount')
  const row = page.get('#question-42')
  expect(row.find('a,textarea').exists()).toBe(false)
  expect(page.text()).not.toContain('Accept 1 recommended')
  expect(row.find('button').exists()).toBe(false)
})
