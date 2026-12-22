import {
  keepPreviousData,
  QueryClient,
  useQuery,
  useQueryClient,
  type Query,
  type QueryKey,
} from '@tanstack/vue-query'
import {
  computed,
  onScopeDispose,
  shallowRef,
  toValue,
  watch,
  type MaybeRefOrGetter,
  type Ref,
} from 'vue'
import { ask, Refused } from './actions'

/** The client the app provides. A read that fails is not retried: what the page showed stays
 *  until the next poll or change reads it again, and a read that stays failed says so. Nothing is
 *  read again on focus. The socket requests snapshots on reconnect. */
export function createQueryClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false },
    },
  })
  // Reuse recent reports on short tab and range round trips. Live events still invalidate them.
  for (const root of ['flow', 'factory', 'gate-timings', 'recoveries', 'question-wait']) {
    client.setQueryDefaults([root], { staleTime: 15_000 })
  }
  return client
}

/** A dialog opened from a list must wait for a fresh row, even when the old
 *  list stays visible after a successful save or an unsuccessful read. */
export function editBlock(refreshing: boolean, refusal: string): string {
  if (refreshing) return 'Refreshing the list…'
  return refusal ? 'Select Read again to load the latest version before editing.' : ''
}

interface Refetchable {
  isFetching: Ref<boolean>
  refetch: () => Promise<unknown>
}

/** Read the query under `key` again now, as after a change. A read under way is cancelled first:
 *  one sent before the change must not stand for after it, and Query's own `cancelRefetch` spares
 *  it while the query has no answer yet. */
export async function readAgain(
  client: QueryClient,
  key: QueryKey,
  query: Refetchable,
): Promise<void> {
  if (query.isFetching.value) await client.cancelQueries({ queryKey: key, exact: true })
  await query.refetch()
}

/** A one-time read of `path` under `key` whose every answer, a cached one first, is handed to
 *  `apply`; a refusal leaves what was applied. */
export function useApplied<T>(
  key: QueryKey,
  path: string,
  apply: (answer: T) => void,
  enabled: MaybeRefOrGetter<boolean> = true,
) {
  const { query } = usePageRead(key, (signal) => ask<T>(path, signal), enabled)
  watch(
    query.data,
    (answer) => {
      if (answer) apply(answer)
    },
    { immediate: true },
  )
  return query
}

/** Whether a read the shown pages hold got no answer from the board at its latest try, and the
 *  oldest answer still shown from such a read (epoch milliseconds), null when none is shown. A
 *  refusal is an answer: the board gave its reason. */
export interface Unanswered {
  failing: boolean
  since: number | null
}

export function useUnanswered(): Readonly<Ref<Unanswered>> {
  const cache = useQueryClient().getQueryCache()
  const failures = new Map<Query, number | null>()
  function update(query: Query): boolean {
    if (
      query.getObserversCount() === 0 ||
      query.state.status !== 'error' ||
      query.state.error instanceof Refused
    )
      return failures.delete(query)
    const since = query.state.data === undefined ? null : query.state.dataUpdatedAt
    if (failures.get(query) === since) return false
    failures.set(query, since)
    return true
  }
  function summary(): Unanswered {
    let since: number | null = null
    for (const time of failures.values()) {
      if (time !== null && (since === null || time < since)) since = time
    }
    return { failing: failures.size > 0, since }
  }
  for (const query of cache.getAll()) update(query)
  const state = shallowRef(summary())
  const stop = cache.subscribe(({ type, query }) => {
    const changed =
      type === 'removed' || cache.get(query.queryHash) !== query
        ? failures.delete(query)
        : update(query)
    if (!changed) return
    const next = summary()
    if (next.failing !== state.value.failing || next.since !== state.value.since) state.value = next
  })
  onScopeDispose(stop)
  return state
}

/** Active page snapshots are refreshed by live events and explicit user actions. */
export function usePageRead<T>(
  key: MaybeRefOrGetter<QueryKey>,
  read: (signal: AbortSignal) => Promise<T>,
  enabled: MaybeRefOrGetter<boolean> = true,
) {
  const client = useQueryClient()
  const queryKey = computed(() => toValue(key))
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => read(signal),
    enabled: computed(() => toValue(enabled)),
    // A new key (another page of the list) keeps the last answer shown until its own arrives.
    placeholderData: keepPreviousData,
  })
  return {
    query,
    data: computed(() => query.data.value ?? null),
    refresh: () => readAgain(client, queryKey.value, query),
  }
}
