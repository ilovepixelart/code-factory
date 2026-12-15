import { queryOptions } from '@tanstack/vue-query'
import { ask } from './actions'
import type { RangeKey } from './analytics'

export function flowReport<T>(
  ...key: ['gate-timings'] | ['recoveries' | 'question-wait', RangeKey]
) {
  const [name, range] = key
  const path = '/api/' + name + (range ? '?range=' + range : '')
  return queryOptions({
    queryKey: key,
    queryFn: ({ signal }) => ask<T>(path, signal),
  })
}
