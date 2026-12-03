import { useQueryClient } from '@tanstack/vue-query'
import { ref, watch, type InjectionKey, type Ref } from 'vue'
import { keys } from './queryKeys'

const FIRST_RETRY_MS = 1500
const MAX_RETRY_MS = 30000

interface TeamLive {
  ready: Readonly<Ref<boolean>>
  refresh: (key: readonly unknown[]) => Promise<void>
}
export const TEAM_LIVE: InjectionKey<TeamLive> = Symbol('team live')

/** The shell owns one connection and coalesces HTTP reads for its active queries. */
export function useTeamLive(enabled: () => boolean): TeamLive {
  const client = useQueryClient()
  const ready = ref(false)
  const running = new Map<string, Promise<void>>()
  const pending = new Set<string>()
  function refresh(key: readonly unknown[]): Promise<void> {
    const hash = JSON.stringify(key)
    pending.add(hash)
    const existing = running.get(hash)
    if (existing) return existing
    const filters = { queryKey: key, exact: true, type: 'active' as const }
    const work = Promise.resolve().then(async () => {
      try {
        do {
          const query = client.getQueryCache().find(filters)
          if (query?.state.fetchStatus === 'fetching') await query.promise?.catch(() => undefined)
          pending.delete(hash)
          await client.invalidateQueries(filters, { cancelRefetch: false })
        } while (pending.has(hash))
      } finally {
        running.delete(hash)
        pending.delete(hash)
      }
    })
    running.set(hash, work)
    return work
  }
  watch(
    enabled,
    (on, _, cleanup) => {
      if (!on || typeof WebSocket === 'undefined') return
      let stopped = false
      let retryMs = FIRST_RETRY_MS
      let timer: ReturnType<typeof setTimeout>
      let socket: WebSocket
      function connect(): void {
        const url = new URL('/api/live', window.location.href)
        url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
        socket = new WebSocket(url)
        socket.onmessage = ({ data }: MessageEvent<string>) => {
          const event = JSON.parse(data) as { type: string; repository: string; ticket: string }
          if (event.type === 'unavailable') ready.value = false
          if (event.type === 'ready') {
            ready.value = true
            retryMs = FIRST_RETRY_MS
            for (const query of client.getQueryCache().findAll({ type: 'active' })) {
              void refresh(query.queryKey)
            }
          } else if (event.type === 'question' || event.type === 'post') {
            if (event.type === 'question') {
              void refresh(keys.inbox)
              void refresh(keys.inboxCount)
            }
            void refresh(keys.ticket(event.repository, event.ticket))
          }
        }
        socket.onclose = ({ code }) => {
          if (stopped) return
          ready.value = false
          if (code === 1008) void refresh(keys.board)
          timer = setTimeout(connect, retryMs)
          retryMs = Math.min(retryMs * 2, MAX_RETRY_MS)
        }
      }
      connect()
      cleanup(() => {
        stopped = true
        ready.value = false
        clearTimeout(timer)
        socket.onmessage = null
        socket.close()
      })
    },
    { immediate: true },
  )
  return { ready, refresh }
}
