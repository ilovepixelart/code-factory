import { useQuery } from '@tanstack/vue-query'
import { afterEach, expect, test, vi } from 'vitest'
import { keys } from '@/lib/queryKeys'
import { useTeamLive } from '@/lib/teamLive'
import { inQuery } from '../../support/query'

afterEach(() => vi.unstubAllGlobals())

test('a burst during an HTTP read schedules one trailing read for the affected ticket', async () => {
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
      receive?.({ data: JSON.stringify({ type: 'question', repository: 'repo', ticket: 'CF-1' }) })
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
