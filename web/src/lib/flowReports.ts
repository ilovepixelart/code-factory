import { queryOptions } from '@tanstack/vue-query'
import { ask } from './actions'
import type { RangeKey } from './analytics'

const endpoints = {
  'gate-timings': '/api/gate-timings',
  recoveries: '/api/recoveries',
  'question-wait': '/api/question-wait',
}

export function flowReport<T>(
  ...key: ['gate-timings'] | ['recoveries' | 'question-wait', RangeKey]
) {
  const [name, range] = key
  const path = endpoints[name] + (range ? '?range=' + range : '')
  return queryOptions({
    queryKey: key,
    queryFn: ({ signal }) => ask<T>(path, signal),
  })
}
