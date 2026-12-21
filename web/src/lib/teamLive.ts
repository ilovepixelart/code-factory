import { useQueryClient, type Query, type QueryClient } from '@tanstack/vue-query'
import { inject, onScopeDispose, ref, watch, type InjectionKey, type Ref } from 'vue'
import type { Inbox } from './metrics'
import {
  BENCHMARKS_PATH,
  IMPROVEMENTS_PATH,
  FACTORY_DASHBOARD_PATH,
  FACTORY_SCORERS_PATH,
  keys,
  PULL_SERIES_PATH,
} from './queryKeys'

const FIRST_RETRY_MS = 1500
// The server sends a frame at least every 15 seconds.
const SILENCE_MS = 45000
const MAX_RETRY_MS = 30000

type LiveEvent =
  | { type: 'ready' | 'unavailable' | 'heartbeat' | 'usage' }
  | { type: 'config' }
  | { type: 'question' | 'post'; repository: string; ticket: string }
  | { type: 'session'; session: string }
  | {
      type: 'views'
      group: keyof typeof affectedViews
      ticket?: string
      repository?: string
      preview_repository?: string
    }

const affectedViews = {
  factory: [FACTORY_DASHBOARD_PATH],
  benchmarks: [BENCHMARKS_PATH],
  improvements: [FACTORY_DASHBOARD_PATH, IMPROVEMENTS_PATH],
  scorers: [FACTORY_DASHBOARD_PATH, FACTORY_SCORERS_PATH],
  archive: ['archive'],
  memory: ['memory'],
  flow: ['flow', PULL_SERIES_PATH],
  repositories: [
    'board',
    'agents',
    'team',
    'repositories',
    'memory',
    'preview',
    'flow',
    FACTORY_DASHBOARD_PATH,
    FACTORY_SCORERS_PATH,
  ],
  tickets: ['board', 'tickets', 'team', 'agents', 'inbox', 'flow', FACTORY_DASHBOARD_PATH],
  work: ['board', 'tickets', 'team', 'agents', 'inbox'],
  checks: ['board', 'setup-check', 'tickets', 'team', 'inbox'],
  agents: ['board', 'agents', 'team'],
  attention: ['inbox', 'board', 'team'],
  'startup-log': keys.startupLog,
  workers: ['health'],
} as const

interface TeamLive {
  ready: Readonly<Ref<boolean>>
  usage: (sessions: string[]) => void
  refresh: (key: readonly unknown[]) => Promise<void>
}
export const TEAM_LIVE: InjectionKey<TeamLive> = Symbol('team live')

export function useUsageWatch(ids: () => string[]): void {
  const team = inject(TEAM_LIVE, null)
  watch(
    () => JSON.stringify(ids()),
    () => team?.usage(ids()),
    { immediate: true },
  )
  onScopeDispose(() => team?.usage([]))
}

async function refreshAttention(client: QueryClient, refresh: TeamLive['refresh']): Promise<void> {
  const items = client.getQueryCache().find({ queryKey: keys.inbox, exact: true })
  if (items?.isActive()) {
    const previousUpdates = items.state.dataUpdateCount
    await refresh(keys.inbox)
    const page = client.getQueryData<Inbox>(keys.inbox)
    if (
      items.isActive() &&
      items.state.status === 'success' &&
      items.state.dataUpdateCount > previousUpdates &&
      page
    ) {
      // Cancel an older badge poll before publishing the list snapshot.
      void client.cancelQueries({ queryKey: keys.inboxCount, exact: true })
      client.setQueryData(keys.inboxCount, { count: page.count, latest: page.latest })
      return
    }
  }
  await refresh(keys.inboxCount)
}

function refreshMemory(
  client: QueryClient,
  refresh: TeamLive['refresh'],
  changedRepository?: string,
) {
  const queries = client.getQueryCache().findAll({ queryKey: ['memory'], type: 'active' })
  for (const { queryKey } of queries) {
    const repository = queryKey[2]
    if (!repository || !changedRepository || repository === changedRepository)
      void refresh(queryKey)
  }
}

function includesTicket(event: Extract<LiveEvent, { type: 'views' | 'config' }>, ticket: unknown) {
  return event.type === 'config' || !event.ticket || event.ticket === ticket
}

function refreshable(query: Query, families: readonly string[]) {
  const [root, path] = query.queryKey
  const report = root === 'gate-timings' || root === 'recoveries' || root === 'question-wait'
  const category = root === 'factory' ? path : root
  const family = report ? 'flow' : String(category)
  if (family === 'inbox' || !families.includes(family)) return false
  if (query.isActive()) return true
  if (family === 'flow' || root === 'factory') query.invalidate()
  return false
}
function refreshViews(
  client: QueryClient,
  refresh: TeamLive['refresh'],
  event: Extract<LiveEvent, { type: 'views' | 'config' }>,
) {
  if (event.type === 'views' && event.preview_repository && event.ticket) {
    void refresh(keys.preview(event.preview_repository, event.ticket))
    return
  }
  if (event.type === 'views' && event.group === 'memory') {
    refreshMemory(client, refresh, event.repository)
    return
  }
  const families: readonly string[] =
    event.type === 'config'
      ? [...affectedViews.work, ...affectedViews.scorers, 'preview']
      : affectedViews[event.group]
  if (families.includes('inbox')) void refreshAttention(client, refresh)
  for (const query of client.getQueryCache().getAll()) {
    if (!refreshable(query, families)) continue
    if (query.queryKey[0] === 'tickets' && !includesTicket(event, query.queryKey[2])) continue
    void refresh(query.queryKey)
  }
}

function routeEvent(event: LiveEvent, client: QueryClient, refresh: TeamLive['refresh']): void {
  const cache = client.getQueryCache()
  switch (event.type) {
    case 'ready':
      void refreshAttention(client, refresh)
      for (const query of cache.findAll({ type: 'active' })) {
        if (query.queryKey[0] !== keys.inbox[0]) void refresh(query.queryKey)
      }
      break
    case 'usage':
      for (const query of cache.findAll({ queryKey: ['sessions', 'usage'], type: 'active' }))
        void refresh(query.queryKey)
      break
    case 'views':
    case 'config':
      refreshViews(client, refresh, event)
      break
    case 'session':
      for (const query of cache.findAll({ queryKey: keys.sessionLists, type: 'active' }))
        void refresh(query.queryKey)
      void refresh(keys.session(event.session))
      void refresh(keys.team)
      void refresh(keys.board)
      void refreshAttention(client, refresh)
      break
    case 'question':
      void refreshAttention(client, refresh)
      // The Inbox renders questions from its own snapshot. Tickets reads the board on entry.
      if (cache.find({ queryKey: keys.inbox, exact: true })?.isActive())
        void client.invalidateQueries({ queryKey: keys.board, exact: true, refetchType: 'none' })
      else void refresh(keys.board)
      void refresh(keys.ticket(event.repository, event.ticket))
      break
    case 'post':
      void refresh(keys.ticket(event.repository, event.ticket))
      break
  }
}

function queryRefresh(client: QueryClient): TeamLive['refresh'] {
  const running = new Map<string, Promise<void>>()
  const pending = new Set<string>()
  function refresh(key: readonly unknown[]): Promise<void> {
    const hash = JSON.stringify(key)
    pending.add(hash)
    const existing = running.get(hash)
    if (existing) return existing
    const filters = { queryKey: key, exact: true, type: 'active' as const }
    async function read(): Promise<void> {
      const query = client.getQueryCache().find(filters)
      if (query?.state.fetchStatus === 'fetching') await query.promise?.catch(() => undefined)
      pending.delete(hash)
      await client.invalidateQueries(filters, { cancelRefetch: false })
      if (pending.has(hash)) return read()
      running.delete(hash)
    }
    const work = Promise.resolve()
      .then(read)
      .catch((error: unknown) => {
        running.delete(hash)
        pending.delete(hash)
        throw error
      })
    running.set(hash, work)
    return work
  }
  return refresh
}

/** The shell owns one connection and coalesces HTTP reads for its active queries. */
export function useTeamLive(enabled: () => boolean): TeamLive {
  const client = useQueryClient()
  const ready = ref(false)
  const refresh = queryRefresh(client)
  let subscribed: string[] = []
  let connection: WebSocket | undefined
  function usage(sessions: string[]) {
    subscribed = sessions
    if (ready.value && connection?.readyState === 1) {
      connection.send(JSON.stringify({ type: 'usage', sessions }))
    }
  }
  watch(
    enabled,
    (on, _, cleanup) => {
      if (!on || typeof WebSocket === 'undefined') return
      let stopped = false
      let retryMs = FIRST_RETRY_MS
      let timer: ReturnType<typeof setTimeout>
      let watchdog: ReturnType<typeof setTimeout>
      let socket: WebSocket
      function connect(): void {
        const url = new URL('/api/live', window.location.href)
        url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
        socket = new WebSocket(url)
        connection = socket
        function monitor() {
          clearTimeout(watchdog)
          watchdog = setTimeout(() => {
            // A half-open connection may never complete the close handshake.
            socket.onmessage = null
            socket.onclose = null
            socket.close()
            retry(1006)
          }, SILENCE_MS)
        }
        monitor()
        socket.onmessage = ({ data }: MessageEvent<string>) => {
          monitor()
          const event = JSON.parse(data) as LiveEvent
          if (event.type === 'unavailable') ready.value = false
          if (event.type === 'ready') {
            ready.value = true
            if (connection?.readyState === 1) connection.send(JSON.stringify({ type: 'config' }))
            if (subscribed.length) usage(subscribed)
            retryMs = FIRST_RETRY_MS
          }
          if (event.type === 'views' && event.group === 'repositories' && socket.readyState === 1)
            socket.send(JSON.stringify({ type: 'config' }))
          if (event.type === 'session' && subscribed.includes(event.session)) usage(subscribed)
          routeEvent(event, client, refresh)
        }
        socket.onclose = ({ code }) => {
          retry(code)
        }
        function retry(code: number) {
          clearTimeout(watchdog)
          if (stopped) return
          const readyBeforeClose = ready.value
          ready.value = false
          if (code === 1008 && readyBeforeClose) void refresh(keys.board)
          timer = setTimeout(connect, retryMs)
          retryMs = Math.min(retryMs * 2, MAX_RETRY_MS)
        }
      }
      connect()
      cleanup(() => {
        stopped = true
        ready.value = false
        clearTimeout(timer)
        clearTimeout(watchdog)
        socket.onmessage = null
        socket.close()
      })
    },
    { immediate: true },
  )
  return { ready, refresh, usage }
}
