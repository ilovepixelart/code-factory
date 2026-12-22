<script setup lang="ts">
import { useTicketLabel } from '@/lib/ticketLabel'
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { keys } from '../lib/queryKeys'
import { ask } from '../lib/actions'
import { ticketHref } from '../lib/ticket'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { ArrowDown01Icon, Activity01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

interface StartupEvent {
  at: string
  ticket: string
  repository: string
  stage: string
  source: string
  reason: string
  diagnostic?: string
  agent?: string
  run_id?: string
}
const props = defineProps<{ ticket?: { repository: string; id: string } }>()
const ticketLabel = useTicketLabel()
const open = ref(false)
const { data, error, isFetching } = useQuery({
  queryKey: keys.startupLog,
  queryFn: ({ signal }) => ask<StartupEvent[]>('/api/agents/startup-log', signal),
  enabled: open,
})
const entries = computed(() => {
  const shown = new Set<string>()
  return (data.value ?? []).filter((row) => {
    if (
      props.ticket &&
      (row.ticket !== props.ticket.id || row.repository !== props.ticket.repository)
    )
      return false
    if (!row.run_id) return true
    if (shown.has(row.run_id)) return false
    shown.add(row.run_id)
    return true
  })
})
</script>

<template>
  <Collapsible v-model:open="open" class="mb-5 rounded-lg border bg-card" data-startup-log>
    <CollapsibleTrigger as-child>
      <Button type="button" variant="ghost" class="w-full justify-start px-4">
        <HugeiconsIcon :icon="Activity01Icon" aria-hidden="true" />
        Startup logs
        <HugeiconsIcon
          :icon="ArrowDown01Icon"
          class="ml-auto motion-safe:transition-transform"
          :class="{ 'rotate-180': open }"
        />
      </Button>
    </CollapsibleTrigger>
    <CollapsibleContent class="border-t px-4 py-3 text-sm wrap-anywhere">
      <p class="text-muted-foreground">
        Recent holds and failures since the board started{{
          ticket ? ' · filtered to ' + ticketLabel(ticket.repository, ticket.id) : ''
        }}
      </p>
      <Alert v-if="error" variant="destructive" class="mt-3"
        ><AlertDescription>Could not refresh startup logs.</AlertDescription></Alert
      >
      <output v-else-if="!entries.length" aria-label="Startup logs" class="block pt-3">
        {{ isFetching ? 'Loading…' : 'No startup issues recorded.' }}
      </output>
      <ol class="mt-2 max-h-80 divide-y overflow-auto overscroll-contain">
        <li
          v-for="entry in entries"
          :key="
            entry.run_id ||
            JSON.stringify([
              entry.at,
              entry.repository,
              entry.ticket,
              entry.stage,
              entry.source,
              entry.reason,
            ])
          "
          class="py-3"
        >
          <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
            <RouterLink
              class="font-medium text-foreground underline underline-offset-4"
              :to="ticketHref(entry.repository, entry.ticket)"
              >{{ entry.repository }} /
              {{ ticketLabel(entry.repository, entry.ticket) }}</RouterLink
            >
            <span>{{ entry.source }} · {{ entry.stage }}</span>
            <span v-if="entry.agent">{{ entry.agent }}</span>
            <time class="tabular-nums sm:ml-auto" :datetime="entry.at">{{
              new Date(entry.at).toLocaleString()
            }}</time>
          </div>
          <p class="mt-1 font-medium">{{ entry.diagnostic || entry.reason }}</p>
          <p v-if="entry.diagnostic" class="mt-1 text-muted-foreground">{{ entry.reason }}</p>
          <a
            v-if="entry.run_id"
            class="mt-2 inline-block underline underline-offset-4"
            :href="`/api/runs/${encodeURIComponent(entry.run_id)}/log`"
            target="_blank"
            rel="noopener noreferrer"
            >Open run log · {{ entry.run_id }}</a
          >
        </li>
      </ol>
    </CollapsibleContent>
  </Collapsible>
</template>
