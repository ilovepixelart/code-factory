import { useQueryClient } from '@tanstack/vue-query'
import { watch } from 'vue'
import { keys } from './queryKeys'

const FIRST_RETRY_MS = 1500
const MAX_RETRY_MS = 30000

/** The shell owns one connection. Reconnects recover from the current HTTP snapshots. */
export function useTeamLive(enabled: () => boolean): void {
  const client = useQueryClient()
  watch(
    enabled,
    (on, _, cleanup) => {
      if (!on || typeof WebSocket === 'undefined') return
      let stopped = false
      let retryMs = FIRST_RETRY_MS
      let timer: ReturnType<typeof setTimeout>
      let socket: WebSocket
      const pending = new Set<string>()
      const running = new Set<string>()
      async function refresh(key: readonly unknown[]): Promise<void> {
        const hash = JSON.stringify(key)
        if (running.has(hash)) {
          pending.add(hash)
          return
        }
        running.add(hash)
        try {
          do {
            const filters = { queryKey: key, exact: true, type: 'active' as const }
            const query = client.getQueryCache().find(filters)
            if (query?.state.fetchStatus === 'fetching') await query.promise?.catch(() => undefined)
            // This read covers every event received before it starts.
            pending.delete(hash)
            if (!stopped) await client.invalidateQueries(filters, { cancelRefetch: false })
          } while (!stopped && pending.has(hash))
        } finally {
          running.delete(hash)
        }
      }
      function connect(): void {
        const url = new URL('/api/live', window.location.href)
        url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
        socket = new WebSocket(url)
        socket.onmessage = ({ data }: MessageEvent<string>) => {
          const event = JSON.parse(data) as { type: string; repository: string; ticket: string }
          if (event.type === 'ready') {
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
          if (code === 1008) void refresh(keys.board)
          timer = setTimeout(connect, retryMs)
          retryMs = Math.min(retryMs * 2, MAX_RETRY_MS)
        }
      }
      connect()
      cleanup(() => {
        stopped = true
        clearTimeout(timer)
        socket.onmessage = null
        socket.close()
      })
    },
    { immediate: true },
  )
}
