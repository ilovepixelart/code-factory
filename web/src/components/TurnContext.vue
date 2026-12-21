<script setup lang="ts">
import { computed, nextTick } from 'vue'
import { ArrowRight01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyHeader } from '@/components/ui/empty'
import type { Turn } from '../lib/sessions'
import { turnEvidence } from '../lib/turnEvidence'

const props = defineProps<{ turn: Turn }>()
// The trace keeps collapsed agent rows mounted. Reveal only the containing group.
async function locate(event: MouseEvent, seq: number) {
  const source = event.currentTarget as HTMLElement
  const turn = source.closest('[data-turn]')
  const row = () => turn?.querySelector<HTMLElement>(`[data-trace-seq="${String(seq)}"]`)
  const agent = row()?.closest('[data-agent][data-state="closed"]')
  if (agent) {
    agent.querySelector<HTMLButtonElement>('[data-slot="collapsible-trigger"]')?.click()
    await nextTick()
  }
  row()?.focus()
  // The disclosure may still be hidden during its first layout. Do not steal
  // focus if the reader has already moved to another control.
  if (agent && document.activeElement === source) {
    requestAnimationFrame(() => {
      if (document.activeElement === source) row()?.focus()
    })
  }
}
const groups = computed(() => turnEvidence(props.turn.entries))
</script>

<template>
  <Collapsible class="mb-2 rounded-lg bg-muted/40 text-sm" data-turn-context>
    <CollapsibleTrigger
      :aria-label="'Context for turn ' + turn.index"
      class="group/context flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left focus-visible:ring-2 focus-visible:ring-ring"
    >
      <HugeiconsIcon
        :icon="ArrowRight01Icon"
        aria-hidden="true"
        class="size-4 transition-transform group-data-[state=open]/context:rotate-90"
      />
      <span class="font-medium">Context</span>
      <span class="text-muted-foreground">{{
        turn.continued ? 'Partial turn' : 'Recorded events'
      }}</span>
    </CollapsibleTrigger>
    <CollapsibleContent class="grid gap-3 px-3 pb-3">
      <p v-if="turn.continued">
        Earlier entries are outside this window. Use Show earlier to see more.
      </p>
      <template v-if="groups.length">
        <p>
          <strong>Measured</strong> · Selected event types in this turn. Choose a sequence number to
          inspect the original entry.
        </p>
        <ul class="divide-y">
          <li
            v-for="group in groups"
            :key="group.label"
            class="flex flex-wrap items-center justify-between gap-2 py-1.5"
          >
            <span class="font-medium tabular-nums"
              >{{ group.label }} · {{ group.sequences.length }}
              <span v-if="group.failed" class="text-destructive">
                · {{ group.failed }} failed or denied</span
              >
            </span>
            <div class="flex max-h-28 flex-wrap gap-1 overflow-auto">
              <Button
                v-for="seq in group.sequences"
                :key="seq"
                type="button"
                variant="outline"
                size="sm"
                :aria-label="group.label + ', show event ' + seq + ' in trace'"
                @click="locate($event, seq)"
                >#{{ seq }}</Button
              >
            </div>
          </li>
        </ul>
      </template>
      <Empty v-else
        ><EmptyHeader
          ><EmptyDescription
            >No identifiable prompt or source requests in the visible entries.</EmptyDescription
          ></EmptyHeader
        ></Empty
      >
      <p class="text-muted-foreground">
        <strong>Unavailable</strong> · Token use by source, memory contents and context changes.
        Requests do not establish what the model used. No estimates are shown.
      </p>
    </CollapsibleContent>
  </Collapsible>
</template>
