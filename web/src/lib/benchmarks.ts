import { useInfiniteQuery, useQueryClient } from '@tanstack/vue-query'
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { ask } from './actions'
import { bounds, rangeOf } from './factory'
import { BENCHMARKS_PATH, keys } from './queryKeys'
import { readAgain } from './queries'

export interface BenchmarkResult {
  id: number
  repository: string
  set_name: string
  recorded_at: string
  kind: 'build' | 'review'
  runs: number
  cost: number | null
  pass_at_1: number | null
  pass_at_k: number | null
  caught: number | null
  false_findings: number | null
  failed: number | null
  setup: {
    stage: string
    model: string
    runtime: string
    agent: string
    instructions: string
    memory: boolean
    lesson: string
    connection: string
  }
  benchmark: {
    revision: string
    runner: string
    k: number | null
    cases?: { passed: number; failed: number; skipped: number; cancelled: number } | null
  }
}

interface Page {
  items: BenchmarkResult[]
  next_cursor: number | null
}
interface Continuation {
  from: string
  to: string
  cursor: string
}

export function useBenchmarks() {
  const route = useRoute()
  const range = computed(() => rangeOf(route.query.range))
  const client = useQueryClient()
  const queryKey = computed(() => keys.factory(BENCHMARKS_PATH, range.value))
  const query = useInfiniteQuery({
    queryKey,
    initialPageParam: null as Continuation | null,
    queryFn: async ({ pageParam, queryKey, signal }) => {
      const window = pageParam ?? bounds(queryKey[2] ?? '7d', new Date())
      const params = new URLSearchParams(window)
      const page = await ask<Page>(BENCHMARKS_PATH + '?' + params.toString(), signal)
      return { ...page, from: window.from, to: window.to }
    },
    getNextPageParam: (page) =>
      page.next_cursor === null
        ? undefined
        : {
            from: page.from,
            to: page.to,
            cursor: String(page.next_cursor),
          },
  })
  const groups = computed(() => {
    const rows = query.data.value?.pages.flatMap((page) => page.items) ?? []
    const grouped = new Map<
      string,
      { key: string; first: BenchmarkResult; items: BenchmarkResult[] }
    >()
    for (const row of rows) {
      const key = JSON.stringify([
        row.repository,
        row.set_name,
        row.benchmark.revision,
        row.setup.stage,
        row.kind,
        row.benchmark.k,
      ])
      const group = grouped.get(key)
      if (group) group.items.push(row)
      else grouped.set(key, { key, first: row, items: [row] })
    }
    return [...grouped.values()]
  })
  return { query, groups, refresh: () => readAgain(client, queryKey.value, query) }
}
