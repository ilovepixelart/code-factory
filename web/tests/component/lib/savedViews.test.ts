import { afterEach, expect, test, vi } from 'vitest'
import { notice } from '@/lib/notice'
import { answer, deferred } from '../../support/board'
import { useSavedViews } from '@/lib/savedViews'

afterEach(() => {
  vi.unstubAllGlobals()
})

test('deleting_a_view_names_it_in_the_path_and_sends_no_body', async () => {
  const sent: { method: string; url: string; body: unknown }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init?: RequestInit) => {
      sent.push({ method: init?.method ?? 'GET', url, body: init?.body ?? null })
      const answer = (init?.method ?? 'GET') === 'GET' ? [] : {}
      return Promise.resolve(new Response(JSON.stringify(answer), { status: 200 }))
    }),
  )

  await useSavedViews().remove('My bugs today')

  expect(sent[0]).toEqual({
    method: 'DELETE',
    url: '/api/views/My%20bugs%20today',
    body: null,
  })
})

test.each([200, 503])(
  'a late list response (%s) cannot displace the current command results',
  async (status) => {
    const pending = deferred<Response>()
    const current = [{ name: 'This week', query: 'label=urgent' }]
    const api = vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValueOnce(answer(current))
    vi.stubGlobal('fetch', api)
    const menu = useSavedViews()
    const commands = useSavedViews()
    const first = menu.refresh()
    await commands.refresh()
    const previous = notice.text
    pending.resolve(answer(status === 200 ? [] : { detail: 'Too late' }, status))
    await first
    expect(commands.views.value).toEqual(current)
    expect(notice.text).toBe(previous)
  },
)

test.each(['My bugs/today', '.', '..'])(
  'use a query for a view that cannot be a path segment (%s)',
  async (name) => {
    const fetch = vi.fn().mockResolvedValueOnce(answer({})).mockResolvedValueOnce(answer([]))
    vi.stubGlobal('fetch', fetch)
    await useSavedViews().remove(name)
    expect(fetch).toHaveBeenNthCalledWith(
      1,
      '/api/views?name=' + encodeURIComponent(name),
      expect.objectContaining({ method: 'DELETE' }),
    )
    expect(fetch.mock.calls[0]?.[1]).not.toHaveProperty('body')
  },
)
