<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import { computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
import { ask, Refused } from '../lib/actions'
import { keys } from '../lib/queryKeys'
import { ticketHref } from '../lib/ticket'
import NotFound from './NotFound.vue'

const route = useRoute()
const router = useRouter()
const id = computed(() => String(route.params.id).toUpperCase())
const lookup = useQuery({
  queryKey: computed(() => keys.ticketAddress(id.value)),
  queryFn: ({ signal }) =>
    ask<{ repository: string }>(`/api/tickets/${encodeURIComponent(id.value)}`, signal),
  retry: false,
})
const missing = computed(
  () => lookup.error.value instanceof Refused && lookup.error.value.status === 404,
)
watch(
  lookup.data,
  (address) => {
    if (address)
      void router.replace({
        path: ticketHref(address.repository, id.value),
        query: route.query,
        hash: route.hash,
      })
  },
  { immediate: true },
)
</script>

<template>
  <NotFound v-if="missing" />
  <div v-else class="page-wide">
    <div v-if="lookup.isError.value" role="alert" class="grid justify-items-start gap-3">
      <p>Could not load {{ id }}.</p>
      <Button type="button" variant="secondary" @click="lookup.refetch()">Retry</Button>
    </div>
    <output v-else aria-label="Ticket loading status">Opening {{ id }}…</output>
  </div>
</template>
