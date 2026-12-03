import { useQueryClient } from '@tanstack/vue-query'
import { watch } from 'vue'
import { keys } from './queryKeys'

/** The shell owns one connection. Reconnects recover from the current HTTP snapshots. */
export function useTeamLive(enabled: () => boolean): void {
  const client = useQueryClient()
  watch(
    enabled,
    (on, _, cleanup) => {
      if (!on || typeof WebSocket === 'undefined') return
      let stopped = false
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
            for (const query of client.getQueryCache().findAll({ type: 'active' })) {
              void refresh(query.queryKey)
            }
          } else if (event.type === 'question') {
            void refresh(keys.inbox)
            void refresh(keys.inboxCount)
            void refresh(keys.ticket(event.repository, event.ticket))
          }
        }
        socket.onclose = () => {
          if (!stopped) timer = setTimeout(connect, 1500)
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
