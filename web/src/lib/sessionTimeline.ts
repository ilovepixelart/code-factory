import { computed, reactive, ref, shallowRef, watch, type Ref } from 'vue'
import { reasonOf, Refused, request } from './actions'
import { refusalText } from './notice'
import { usePageRead } from './queries'
import { keys } from './queryKeys'
import type { Entry, Session } from './sessions'

// Whole timelines can span tens of megabytes (CF-1066).
const PAGE = 500

interface Timeline {
  session: Session & { age_seconds?: number }
  entries: Entry[]
  total: number
  earlier_prompts: number
}

async function readTimeline(
  id: string,
  last: number,
  first: number | undefined,
  signal: AbortSignal,
): Promise<Timeline | null> {
  const params = new URLSearchParams({ last: String(last) })
  if (first !== undefined) params.set('first_seq', String(first))
  const path = `/api/sessions/${encodeURIComponent(id)}/timeline?${params.toString()}`
  const response = await request(path, { signal })
  if (response.status === 404) return null
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) throw new Refused(reasonOf(body, response.status), response.status)
  const result = body as Partial<Timeline> | null
  if (result?.session?.session_id !== id || !Array.isArray(result.entries)) {
    throw new Refused('The requested timeline is missing or belongs to another session.')
  }
  return result as Timeline
}

/** Only a successful read of this session can replace the displayed timeline. */
export function useSessionTimeline(id: Readonly<Ref<string>>) {
  const snapshot = shallowRef<Timeline | null>(null)
  const readAt = ref(0)
  // Keeping the expanded size outside the query key gives each session one cached timeline.
  const shown = reactive(new Map<string, number>())
  const last = computed(() => shown.get(id.value) ?? PAGE)
  const asking = ref(false)
  const timeline = usePageRead(
    () => keys.session(id.value),
    (signal) => {
      const expanded =
        last.value > PAGE && snapshot.value?.session.session_id === id.value && !asking.value
      const first = expanded ? snapshot.value?.entries[0]?.seq : undefined
      return readTimeline(id.value, last.value, first, signal)
    },
  )
  const { query, data, refresh } = timeline
  // A retained or placeholder page is insufficient evidence of a current authorized read.
  const currentRead = computed(
    () =>
      query.isSuccess.value && query.isFetchedAfterMount.value && !query.isPlaceholderData.value,
  )
  const contextAvailable = computed(
    () =>
      currentRead.value &&
      data.value?.session.session_id === id.value &&
      snapshot.value?.session.session_id === id.value,
  )
  const missing = computed(() => currentRead.value && data.value === null)
  const failed = computed(() => (query.error.value ? refusalText(query.error.value) : ''))
  watch(
    [id, currentRead, data, query.dataUpdatedAt, query.error],
    () => {
      const error = query.error.value
      const denied = error instanceof Refused && (error.status === 401 || error.status === 403)
      // Retain a prior read through a transient failure only for the same session.
      if (denied || missing.value || snapshot.value?.session.session_id !== id.value) {
        snapshot.value = null
      }
      const answer = data.value
      if (!currentRead.value || answer?.session.session_id !== id.value) return
      readAt.value = query.dataUpdatedAt.value
      snapshot.value = answer
    },
    { immediate: true },
  )
  async function showEarlier(): Promise<void> {
    asking.value = true
    shown.set(id.value, Math.max(last.value, snapshot.value?.entries.length ?? 0) + PAGE)
    try {
      // A read sent before the click requested fewer entries and must not stand for this one.
      await refresh()
    } finally {
      asking.value = false
    }
  }
  return { snapshot, readAt, contextAvailable, refresh, missing, failed, asking, showEarlier }
}
