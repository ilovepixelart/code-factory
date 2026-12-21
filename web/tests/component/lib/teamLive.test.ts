import { useQuery } from '@tanstack/vue-query'
import { afterEach, expect, test, vi } from 'vitest'
import { keys, PULL_SERIES_PATH } from '@/lib/queryKeys'
import { useTeamLive } from '@/lib/teamLive'
import { inQuery } from '../../support/query'

afterEach(() => vi.unstubAllGlobals())

function captureSocket() {
  let receive: ((event: { data: string }) => void) | undefined
  vi.stubGlobal(
    'WebSocket',
    class {
      set onmessage(callback: typeof receive) {
        receive = callback
      }
      close() {
        /* The scope releases the socket. */
      }
    },
  )
  return (event: { data: string }) => receive?.(event)
}

test('a burst during an HTTP read schedules one trailing read for the affected ticket', async () => {
  const receive = captureSocket()
  let finish: (value: string) => void = () => undefined
  const first = new Promise<string>((resolve) => {
    finish = resolve
  })
  const read = vi
    .fn()
    .mockImplementationOnce(() => first)
    .mockResolvedValue('fresh')
  const other = vi.fn().mockResolvedValue('unchanged')
  const tab = inQuery(() => {
    useQuery({ queryKey: keys.ticket('repo', 'CF-1'), queryFn: read })
    useQuery({ queryKey: keys.ticket('repo', 'CF-2'), queryFn: other })
    useTeamLive(() => true)
    return true
  })
  try {
    for (let n = 0; n < 10; n++) {
      receive({ data: JSON.stringify({ type: 'question', repository: 'repo', ticket: 'CF-1' }) })
    }
    finish('old')
    await vi.waitFor(() => {
      expect(tab.client.getQueryData(keys.ticket('repo', 'CF-1'))).toBe('fresh')
    })
    expect(read).toHaveBeenCalledTimes(2)
    expect(other).toHaveBeenCalledTimes(1)
  } finally {
    tab.stop()
  }
})

test('failed connections back off, a ready stream resets the delay, and leaving stops retries', async () => {
  vi.useFakeTimers()
  const sockets: Socket[] = []
  class Socket {
    onclose?: (event: { code: number }) => void
    onmessage?: (event: { data: string }) => void
    constructor() {
      sockets.push(this)
    }
    close() {
      this.onclose?.({ code: 1000 })
    }
  }
  vi.stubGlobal('WebSocket', Socket)
  const tab = inQuery(() => {
    useTeamLive(() => true)
    return true
  })
  try {
    sockets[0]?.onclose?.({ code: 1006 })
    await vi.advanceTimersByTimeAsync(1500)
    expect(sockets).toHaveLength(2)
    sockets[1]?.onclose?.({ code: 1006 })
    await vi.advanceTimersByTimeAsync(2999)
    expect(sockets).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(1)
    sockets[2]?.onmessage?.({ data: '{"type":"ready"}' })
    sockets[2]?.onclose?.({ code: 1006 })
    await vi.advanceTimersByTimeAsync(1500)
    expect(sockets).toHaveLength(4)
    sockets[3]?.onclose?.({ code: 1006 })
    tab.stop()
    await vi.advanceTimersByTimeAsync(30000)
    expect(sockets).toHaveLength(4)
  } finally {
    tab.stop()
    vi.useRealTimers()
  }
})

test('refresh callers share completion through a change arriving during their read', async () => {
  const key = keys.ticket('repo', 'CF-1')
  let release: () => void = () => undefined
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  const read = vi
    .fn()
    .mockResolvedValueOnce('initial')
    .mockImplementationOnce(async () => {
      await held
      return 'stale'
    })
    .mockResolvedValue('current')
  const tab = inQuery(() => {
    useQuery({ queryKey: key, queryFn: read })
    return useTeamLive(() => false)
  })
  try {
    await vi.waitFor(() => {
      expect(tab.client.getQueryData(key)).toBe('initial')
    })
    const first = tab.value.refresh(key)
    await vi.waitFor(() => {
      expect(read).toHaveBeenCalledTimes(2)
    })
    expect(tab.value.refresh(key)).toBe(first)
    expect(tab.value.refresh(key)).toBe(first)
    release()
    await first
    expect(read).toHaveBeenCalledTimes(3)
    expect(tab.client.getQueryData(key)).toBe('current')
  } finally {
    release()
    tab.stop()
  }
})

const oldBadge = { count: 2, latest: 'Old question' }
const newBadge = { count: 1, latest: 'Remaining question' }

function heldBadge() {
  let resolve: (badge: typeof oldBadge) => void = () => undefined
  let reject: (error: Error) => void = () => undefined
  const promise = new Promise<typeof oldBadge>((ok, fail) => {
    resolve = ok
    reject = fail
  })
  return { promise, resolve, reject }
}

async function openInbox() {
  const receive = captureSocket()
  const snapshot = heldBadge()
  const list = vi.fn().mockResolvedValueOnce(oldBadge).mockReturnValue(snapshot.promise)
  const count = vi.fn().mockResolvedValueOnce(oldBadge).mockResolvedValue(newBadge)
  const tab = inQuery(() => {
    useTeamLive(() => true)
    return useQuery({ queryKey: keys.inboxCount, queryFn: count })
  })
  const leave = tab.beside(() => {
    useQuery({ queryKey: keys.inbox, queryFn: list })
  })
  await vi.waitFor(() => {
    expect(tab.client.getQueryData(keys.inbox)).toEqual(oldBadge)
    expect(tab.value.data.value).toEqual(oldBadge)
  })
  async function change(type = 'question') {
    receive({ data: JSON.stringify({ type, repository: 'repo', ticket: 'CF-1' }) })
    await vi.waitFor(() => {
      expect(list).toHaveBeenCalledTimes(2)
    })
  }
  return {
    tab,
    snapshot,
    count,
    leave,
    change,
    close() {
      leave()
      tab.stop()
    },
  }
}

test('leaving the Inbox during a live read refreshes the standalone badge', async () => {
  const inbox = await openInbox()
  try {
    await inbox.change()
    inbox.leave()
    inbox.snapshot.resolve(oldBadge)
    await vi.waitFor(() => {
      expect(inbox.tab.value.data.value).toEqual(newBadge)
    })
    expect(inbox.count).toHaveBeenCalledTimes(2)
  } finally {
    inbox.close()
  }
})

test('a failed live Inbox read falls back to the badge endpoint', async () => {
  const inbox = await openInbox()
  try {
    await inbox.change()
    inbox.snapshot.reject(new Error('Inbox unavailable'))
    await vi.waitFor(() => {
      expect(inbox.tab.value.data.value).toEqual(newBadge)
    })
    expect(inbox.count).toHaveBeenCalledTimes(2)
  } finally {
    inbox.close()
  }
})

test('a count poll arriving after the reconnect snapshot cannot overwrite the badge', async () => {
  const inbox = await openInbox()
  const late = heldBadge()
  try {
    inbox.count.mockReturnValueOnce(late.promise)
    const poll = inbox.tab.value.refetch()
    await inbox.change('ready')
    inbox.snapshot.resolve(newBadge)
    await vi.waitFor(() => {
      expect(inbox.tab.value.data.value).toEqual(newBadge)
    })
    late.resolve(oldBadge)
    await poll
    expect(inbox.tab.client.getQueryData(keys.inboxCount)).toEqual(newBadge)
    expect(inbox.count).toHaveBeenCalledTimes(2)
  } finally {
    late.resolve(oldBadge)
    inbox.close()
  }
})

test('ingest refreshes the active session list and matching timeline', async () => {
  const receive = captureSocket()
  const list = vi.fn().mockResolvedValue('list')
  const changed = vi.fn().mockResolvedValue('timeline')
  const other = vi.fn().mockResolvedValue('other')
  const tab = inQuery(() => {
    useQuery({ queryKey: keys.sessions('/api/sessions?page=2'), queryFn: list })
    useQuery({ queryKey: keys.session('updated'), queryFn: changed })
    useQuery({ queryKey: keys.session('unrelated'), queryFn: other })
    return useTeamLive(() => true)
  })
  try {
    await vi.waitFor(() => {
      expect(tab.client.isFetching()).toBe(0)
    })
    receive({ data: JSON.stringify({ type: 'session', session: 'updated' }) })
    await vi.waitFor(() => {
      expect(changed).toHaveBeenCalledTimes(2)
      expect(list).toHaveBeenCalledTimes(2)
    })
    expect(other).toHaveBeenCalledTimes(1)
  } finally {
    tab.stop()
  }
})

test('work notifications refresh the matching ticket and config changes refresh both', async () => {
  const receive = captureSocket()
  const first = vi.fn().mockResolvedValue('first')
  const second = vi.fn().mockResolvedValue('second')
  const tab = inQuery(() => {
    useQuery({ queryKey: keys.ticket('repo', 'CF-1'), queryFn: first })
    useQuery({ queryKey: keys.ticket('repo', 'CF-2'), queryFn: second })
    return useTeamLive(() => true)
  })
  try {
    await vi.waitFor(() => {
      expect(second).toHaveBeenCalledOnce()
    })
    receive({ data: '{"type":"views","group":"work","ticket":"CF-1"}' })
    await vi.waitFor(() => {
      expect(first).toHaveBeenCalledTimes(2)
    })
    expect(second).toHaveBeenCalledOnce()
    receive({ data: '{"type":"config"}' })
    await vi.waitFor(() => {
      expect(second).toHaveBeenCalledTimes(2)
    })
    expect(first).toHaveBeenCalledTimes(3)
  } finally {
    tab.stop()
  }
})

test('Flow notifications refresh the selected range and leave inactive ranges cached', async () => {
  const receive = captureSocket()
  const read = vi.fn().mockResolvedValue('current')
  const chart = vi.fn().mockResolvedValue('series')
  const panel = vi.fn().mockResolvedValue('panel')
  const tab = inQuery(() => {
    for (const queryKey of [['gate-timings'], ['recoveries', '30d'], ['question-wait', '30d']])
      useQuery({ queryKey, queryFn: panel })
    useQuery({ queryKey: keys.flow('30d'), queryFn: read })
    useQuery({ queryKey: keys.factory(PULL_SERIES_PATH, '30d'), queryFn: chart })
    return useTeamLive(() => true)
  })
  try {
    tab.client.setQueryData(['recoveries', '7d'], 'cached')
    tab.client.setQueryData(keys.flow('7d'), 'previous')
    await vi.waitFor(() => {
      expect(read).toHaveBeenCalledOnce()
    })
    for (const [index, group] of ['flow', 'tickets', 'repositories'].entries()) {
      receive({ data: JSON.stringify({ type: 'views', group }) })
      await vi.waitFor(() => {
        expect(read).toHaveBeenCalledTimes(index + 2)
      })
    }
    expect(panel).toHaveBeenCalledTimes(12)
    expect(tab.client.getQueryState(['recoveries', '7d'])?.isInvalidated).toBe(true)
    expect(chart).toHaveBeenCalledTimes(2)
    expect(tab.client.getQueryData(keys.flow('7d'))).toBe('previous')
    expect(tab.client.getQueryState(keys.flow('7d'))?.isInvalidated).toBe(true)
  } finally {
    tab.stop()
  }
})

test('Factory reads separate dashboard inputs from scorer and configuration changes', async () => {
  const receive = captureSocket()
  const dashboard = vi.fn().mockResolvedValue('dashboard')
  const scorers = vi.fn().mockResolvedValue('scorers')
  const tab = inQuery(() => {
    useQuery({ queryKey: keys.factory('/api/factory/dashboard', '30d'), queryFn: dashboard })
    useQuery({ queryKey: keys.factory('/api/factory/scorers', '30d'), queryFn: scorers })
    return useTeamLive(() => true)
  })
  try {
    await vi.waitFor(() => {
      expect(tab.client.isFetching()).toBe(0)
    })
    receive({ data: '{"type":"views","group":"factory"}' })
    await vi.waitFor(() => {
      expect(dashboard).toHaveBeenCalledTimes(2)
    })
    expect(scorers).toHaveBeenCalledOnce()
    receive({ data: '{"type":"views","group":"scorers"}' })
    await vi.waitFor(() => {
      expect(scorers).toHaveBeenCalledTimes(2)
    })
    receive({ data: '{"type":"config"}' })
    await vi.waitFor(() => {
      expect(scorers).toHaveBeenCalledTimes(3)
      expect(dashboard).toHaveBeenCalledTimes(4)
    })
  } finally {
    tab.stop()
  }
})

test('preview changes refresh only the matching repository and ticket', async () => {
  const receive = captureSocket()
  const changed = vi.fn().mockResolvedValue('ready')
  const other = vi.fn().mockResolvedValue('unchanged')
  const tab = inQuery(() => {
    useQuery({ queryKey: keys.preview('sample', 'CF-1'), queryFn: changed })
    useQuery({ queryKey: keys.preview('sample', 'CF-2'), queryFn: other })
    return useTeamLive(() => true)
  })
  try {
    await vi.waitFor(() => {
      expect(tab.client.isFetching()).toBe(0)
    })
    receive({
      data: '{"type":"views","group":"tickets","ticket":"CF-1","preview_repository":"sample"}',
    })
    await vi.waitFor(() => {
      expect(changed).toHaveBeenCalledTimes(2)
    })
    expect(other).toHaveBeenCalledOnce()
    receive({ data: '{"type":"config"}' })
    await vi.waitFor(() => {
      expect(changed).toHaveBeenCalledTimes(3)
      expect(other).toHaveBeenCalledTimes(2)
    })
  } finally {
    tab.stop()
  }
})

test('Memory refreshes repository choices in scoped and aggregate views', async () => {
  const receive = captureSocket()
  const sample = vi.fn().mockResolvedValue('sample')
  const second = vi.fn().mockResolvedValue('second')
  const all = vi.fn().mockResolvedValue('all')
  const tab = inQuery(() => {
    useQuery({ queryKey: keys.memory('/api/memory?repository=sample', 'sample'), queryFn: sample })
    useQuery({ queryKey: keys.memory('/api/memory?repository=second', 'second'), queryFn: second })
    useQuery({ queryKey: keys.memory('/api/memory'), queryFn: all })
    return useTeamLive(() => true)
  })
  try {
    await vi.waitFor(() => {
      expect(tab.client.isFetching()).toBe(0)
    })
    receive({ data: '{"type":"views","group":"memory","repository":"sample"}' })
    await vi.waitFor(() => {
      expect(all).toHaveBeenCalledTimes(2)
    })
    expect(sample).toHaveBeenCalledTimes(2)
    expect(second).toHaveBeenCalledOnce()
    receive({ data: '{"type":"views","group":"repositories"}' })
    await vi.waitFor(() => {
      expect(all).toHaveBeenCalledTimes(3)
      expect(sample).toHaveBeenCalledTimes(3)
      expect(second).toHaveBeenCalledTimes(2)
    })
  } finally {
    tab.stop()
  }
})

test('a heartbeat extends the deadline and a silent socket is replaced without a close event', async () => {
  vi.useFakeTimers()
  const sockets: Socket[] = []
  class Socket {
    onmessage?: (event: { data: string }) => void
    close = vi.fn()
    constructor() {
      sockets.push(this)
    }
  }
  vi.stubGlobal('WebSocket', Socket)
  const tab = inQuery(() => useTeamLive(() => true))
  try {
    sockets[0]?.onmessage?.({ data: '{"type":"ready"}' })
    await vi.advanceTimersByTimeAsync(30000)
    sockets[0]?.onmessage?.({ data: '{"type":"heartbeat"}' })
    await vi.advanceTimersByTimeAsync(30000)
    expect(tab.value.ready.value).toBe(true)
    await vi.advanceTimersByTimeAsync(15000)
    expect(tab.value.ready.value).toBe(false)
    expect(sockets[0]?.close).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(1500)
    expect(sockets).toHaveLength(2)
    sockets[1]?.onmessage?.({ data: '{"type":"ready"}' })
    expect(tab.value.ready.value).toBe(true)
    tab.stop()
    await vi.advanceTimersByTimeAsync(60000)
    expect(sockets).toHaveLength(2)
  } finally {
    tab.stop()
    vi.useRealTimers()
  }
})

test('startup logs refresh on their own signal and reconnect only while open', async () => {
  const receive = captureSocket()
  const read = vi.fn().mockResolvedValue([])
  const tab = inQuery(() => useTeamLive(() => true))
  const close = tab.beside(() => {
    useQuery({ queryKey: keys.startupLog, queryFn: read })
  })
  try {
    await vi.waitFor(() => {
      expect(read).toHaveBeenCalledTimes(1)
    })
    receive({ data: '{"type":"views","group":"startup-log"}' })
    await vi.waitFor(() => {
      expect(read).toHaveBeenCalledTimes(2)
    })
    receive({ data: '{"type":"ready"}' })
    await vi.waitFor(() => {
      expect(read).toHaveBeenCalledTimes(3)
    })
    close()
    receive({ data: '{"type":"views","group":"startup-log"}' })
    await Promise.resolve()
    expect(read).toHaveBeenCalledTimes(3)
  } finally {
    tab.stop()
  }
})
