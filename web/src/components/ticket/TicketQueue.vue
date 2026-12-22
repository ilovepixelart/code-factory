<script setup lang="ts">
import { computed } from 'vue'
import type { TicketView } from '../../lib/ticket'
import { useTicketLabel } from '@/lib/ticketLabel'
import SchedulerPass from './SchedulerPass.vue'

const { view } = defineProps<{ view: TicketView }>()
const card = computed(() => view.card)
const ticketLabel = useTicketLabel()
const blockerLabel = (id: string) => ticketLabel(view.linked[id]?.repository, id)
const checkedReviewHead = computed(() => {
  const current = card.value
  if (view.current_stage !== 'review' || !current?.head || view.checking || view.ticket.archived)
    return ''
  if (current.pull?.state === 'open' && current.pull.head !== current.head) return ''
  if (view.merge_receipt?.reviewed === current.head) return ''
  return current.check?.passed && current.check.commit === current.head ? current.head : ''
})
</script>

<template>
  <template
    v-if="
      card && !card.runs.length && !card.holder && (card.queue || card.links?.open_blockers.length)
    "
  >
    <p v-if="card.links?.open_blockers.length" class="text-muted-foreground text-sm">
      Waiting for {{ card.links.open_blockers.map(blockerLabel).join(', ') }} to land.
    </p>
    <p
      v-else-if="card.queue_reason === 'waiting_for_capacity'"
      class="text-muted-foreground text-sm"
    >
      Waiting for a slot. The scheduler retries automatically when capacity is available.
    </p>
    <p
      v-else-if="card.queue_reason === 'requires_owner' && checkedReviewHead"
      class="text-muted-foreground text-sm"
    >
      Checks passed on {{ checkedReviewHead.slice(0, 8) }}. Resolve the hold above so Review can run
      on this commit.
    </p>
    <p
      v-else-if="card.queue_reason === 'requires_owner' && !card.links?.open_blockers.length"
      class="text-sm"
    >
      Resolve the hold above, then check the agent options before retrying.
    </p>
    <p
      v-else-if="card.queue === 'next' && !card.links?.open_blockers.length && !view.checking"
      class="text-sm"
    >
      The scheduler will attempt the next run automatically.
    </p>
    <p v-if="card.queue_decided_at" class="text-muted-foreground text-sm">
      Queue decision recorded
      <time :datetime="card.queue_decided_at">{{
        new Date(card.queue_decided_at).toLocaleString()
      }}</time>
    </p>
    <SchedulerPass />
  </template>
</template>
