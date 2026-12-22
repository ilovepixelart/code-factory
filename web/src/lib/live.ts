import { useQuery, useQueryClient } from '@tanstack/vue-query'
import {
  computed,
  inject,
  onScopeDispose,
  provide,
  ref,
  watch,
  type ComputedRef,
  type InjectionKey,
  type Ref,
} from 'vue'
import { reasonOf, Refused, request } from './actions'
import { STAGES, type Board, type Card } from './board'
import { BUILD_HEADER, noteBuild } from './build'
import { refusalText } from './notice'
import { keys } from './queryKeys'

export type LiveState = 'connecting' | 'live' | 'reconnecting'

export interface Live {
  board: Readonly<Ref<Board | null>>
  state: Readonly<Ref<LiveState>>
  /** The board's reason for refusing this browser's reads (403: not signed in), '' while it answers. */
  refused: Readonly<Ref<string>>
  /** Why the latest read failed other than by a refusal, in words, '' once a read answers. */
  failed: Readonly<Ref<string>>
  /** Read the board now, as after a change, instead of at the next poll. */
  refresh: (options?: Refresh) => Promise<void>
  /** Hold the board still, as while a card is dragged: no poll is read, none applied. */
  hold: (still: boolean) => void
  /** Read the board when this page starts following it. */
  follow: () => void
}

interface Refresh {
  /** Read even while the board is held. */
  force?: boolean
  /** Run as the answer arrives, before it is applied, in the same task. */
  beforeApply?: () => void
}

/** The live board, shared by the shell, the board page and the command menu. */
export const BOARD: InjectionKey<Live> = Symbol('board')

// A ticket number is unique across repositories. Index the full board once per
// snapshot so a filter never hides the repository of a parent or blocker.
const BY_TICKET: InjectionKey<ComputedRef<ReadonlyMap<string, Card>>> = Symbol('board cards')

function cardIndex(live: Live | null) {
  return computed(() => {
    const cards = new Map<string, Card>()
    const board = live?.board.value
    if (board) {
      for (const stage of STAGES) {
        for (const card of board.columns[stage]) cards.set(card.id, card)
      }
    }
    return cards
  })
}

export function provideBoardCards(live: Live) {
  provide(BY_TICKET, cardIndex(live))
}

export function useBoardCards() {
  return inject(BY_TICKET, null) ?? cardIndex(inject(BOARD, null))
}

/** What the board query keeps: the board and the ETag it was sent with. */
interface Tagged {
  board: Board
  tag: string
}

/** A read of the board it refused, with the reason it gave. */
class BoardRefused extends Error {
  readonly reason: string
  constructor(reason: string) {
    super(reason)
    this.reason = reason
  }
}

/** Whether a read starts: never while the board is held, as during a drag, unless forced. */
export function readsNow(held: boolean, force: boolean): boolean {
  return !held || force
}

export function useBoard(): Live {
  const client = useQueryClient()
  const held = ref(false)
  const followers = ref(0)
  // Run by the next read as its answer arrives; each read takes it as it starts.
  let forced = false
  let beforeApply: (() => void) | undefined

  async function read(signal: AbortSignal): Promise<Tagged> {
    let before = beforeApply
    beforeApply = undefined
    const kept = client.getQueryData<Tagged>(keys.board)
    const skip = held.value && !forced
    forced = false
    if (skip && kept) return kept
    const settle = (): void => {
      before?.()
      before = undefined
    }
    try {
      const response = await request(
        '/api/board',
        kept?.tag ? { headers: { 'If-None-Match': kept.tag }, signal } : { signal },
      )
      noteBuild(response.headers.get(BUILD_HEADER))
      if (response.status === 304 && kept) return kept
      if (response.status === 403) {
        throw new BoardRefused(reasonOf(await response.json().catch(() => null), 403))
      }
      if (response.status !== 200) {
        const status = response.status
        throw new Refused(reasonOf(await response.json().catch(() => null), status))
      }
      return { board: (await response.json()) as Board, tag: response.headers.get('ETag') ?? '' }
    } finally {
      settle()
    }
  }

  const query = useQuery({
    queryKey: keys.board,
    queryFn: ({ signal }) => read(signal),
  })

  const board = computed(() => query.data.value?.board ?? null)
  const state = computed<LiveState>(() => {
    if (query.status.value === 'success') return 'live'
    return board.value ? 'reconnecting' : 'connecting'
  })
  // A refusal stands until a read answers; a read that did not reach the board leaves it.
  const refused = ref('')
  const failed = ref('')
  watch([query.status, query.error, query.dataUpdatedAt], () => {
    const error = query.error.value
    if (query.status.value === 'success') {
      refused.value = ''
      failed.value = ''
    } else if (error instanceof BoardRefused) refused.value = error.reason
    else if (error) failed.value = refusalText(error)
  })

  async function refresh({ force = false, beforeApply: before }: Refresh = {}): Promise<void> {
    if (!readsNow(held.value, force)) return
    // A read sent before the change must not stand for after it: Query's own cancelRefetch
    // spares a read under way while the board has no answer yet, so it is cancelled here.
    if (query.isFetching.value) await client.cancelQueries({ queryKey: keys.board })
    forced = force
    beforeApply = before
    await query.refetch()
  }
  function hold(still: boolean): void {
    held.value = still
    if (still) void client.cancelQueries({ queryKey: keys.board })
    else if (followers.value) void query.refetch({ cancelRefetch: false })
  }
  function follow(): void {
    followers.value += 1
    if (!query.isFetching.value && !held.value) void query.refetch({ cancelRefetch: false })
    onScopeDispose(() => {
      followers.value -= 1
    })
  }

  return { board, state, refused, failed, refresh, hold, follow }
}
