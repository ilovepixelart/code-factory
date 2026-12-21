<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { keys } from '../lib/queryKeys'
import { ask } from '../lib/actions'
import { ticketHref } from '../lib/ticket'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { ArrowDown01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Button } from '@/components/ui/button'

interface StartupEvent {
  at: string
  ticket: string
  repository: string
  stage: string
  source: string
  reason: string
}
const props = defineProps<{ ticket?: { repository: string; id: string } }>()
const open = ref(false)
const { data, error, isFetching } = useQuery({
  queryKey: keys.startupLog,
  queryFn: ({ signal }) => ask<StartupEvent[]>('/api/agents/startup-log', signal),
  enabled: open,
})
const entries = computed(() =>
  (data.value ?? []).filter(
    (row) =>
      !props.ticket ||
      (row.ticket === props.ticket.id && row.repository === props.ticket.repository),
  ),
)
</script>

<template>
  <Collapsible v-model:open="open" class="mb-5 rounded-lg border bg-card" data-startup-log>
    <CollapsibleTrigger as-child>
      <Button type="button" variant="ghost" class="w-full justify-between px-4">
        Startup logs
        <HugeiconsIcon :icon="ArrowDown01Icon" :class="{ 'rotate-180': open }" />
      </Button>
    </CollapsibleTrigger>
    <CollapsibleContent class="px-4 pb-3 text-sm">
      <p class="text-muted-foreground">
        Last 100 queue holds and failed starts since the board started{{
          ticket ? ' · filtered to ' + ticket.id : ''
        }}
      </p>
      <p v-if="error" role="alert">Could not refresh startup logs.</p>
      <p v-else-if="!entries.length" class="pt-3">
        {{ isFetching ? 'Loading…' : 'No startup issues recorded.' }}
      </p>
      <ol class="mt-2 max-h-80 divide-y overflow-auto">
        <li v-for="(entry, index) in entries" :key="index" class="py-3">
          <div class="flex flex-wrap items-center gap-x-3 text-sm text-muted-foreground">
            <RouterLink
              class="font-medium text-foreground underline underline-offset-4"
              :to="ticketHref(entry.repository, entry.ticket)"
              >{{ entry.repository }} / {{ entry.ticket }}</RouterLink
            >
            <span>{{ entry.source }} · {{ entry.stage }}</span>
            <time :datetime="entry.at">{{ new Date(entry.at).toLocaleString() }}</time>
          </div>
          <p class="mt-1 break-words">{{ entry.reason }}</p>
        </li>
      </ol>
    </CollapsibleContent>
  </Collapsible>
</template>
