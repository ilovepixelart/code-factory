<script setup lang="ts">
import { FieldError } from '@/components/ui/field'
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask } from '../../lib/actions'
import { keys } from '../../lib/queryKeys'

interface Worker {
  name: string
  state?: string
  last_success_at: string | null
  last_failure_at: string | null
  last_failure: string[]
}

const { data } = useQuery({
  queryKey: keys.workers,
  refetchInterval: 15000,
  queryFn: ({ signal }) => ask<{ workers?: Worker[] }>('/api/health/workers', signal),
})
const follower = computed(() => data.value?.workers?.find((entry) => entry.name === 'follower'))
const pass = computed(() => {
  const worker = follower.value
  if (!worker) return null
  const success = Date.parse(worker.last_success_at ?? '')
  const failure = Date.parse(worker.last_failure_at ?? '')
  if (Number.isFinite(failure) && (Number.isNaN(success) || success < failure)) {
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
  <FieldError v-if="follower?.state === 'stopped'">
    The scheduler on this host stopped. Check the worker logs and restart the service before waiting
    for automatic pickup.
  </FieldError>

  <p v-else-if="pass" class="text-muted-foreground text-sm">
    {{ pass.label }} · <time :datetime="pass.at.toISOString()">{{ pass.at.toLocaleString() }}</time>
  </p>
</template>
