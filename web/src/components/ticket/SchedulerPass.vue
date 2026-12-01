<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask } from '../../lib/actions'
import { POLL, keys } from '../../lib/queryKeys'

interface Worker {
  name: string
  last_success_at: string | null
  last_failure_at: string | null
  last_failure: string[]
}

const { data } = useQuery({
  queryKey: keys.workers,
  queryFn: ({ signal }) => ask<{ workers?: Worker[] }>('/api/health/workers', signal),
  refetchInterval: POLL.ticket,
})
const pass = computed(() => {
  const worker = data.value?.workers?.find((entry) => entry.name === 'follower')
  if (!worker) return null
  const success = Date.parse(worker.last_success_at ?? '')
  const failure = Date.parse(worker.last_failure_at ?? '')
  if (Number.isFinite(failure) && !(success >= failure)) {
    return {
      label: `Scheduler pass failed (${worker.last_failure.join(', ')})`,
      at: new Date(failure),
    }
  }
  return Number.isFinite(success)
    ? { label: 'Last successful scheduler pass', at: new Date(success) }
    : null
})
</script>

<template>
  <p v-if="pass" class="text-muted-foreground text-sm">
    {{ pass.label }} · <time :datetime="pass.at.toISOString()">{{ pass.at.toLocaleString() }}</time>
  </p>
</template>
