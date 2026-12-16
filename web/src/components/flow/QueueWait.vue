<script setup lang="ts">
import { useTicketLabel } from '@/lib/ticketLabel'
import { computed, inject } from 'vue'
import { STAGES, STAGE_LABELS } from '../../lib/board'
import { BOARD } from '../../lib/live'
import { useDeliveryClock } from '../../lib/delivery'
import { span } from '../../lib/format'
import TicketHoverCard from '../TicketHoverCard.vue'

const live = inject(BOARD, undefined)
const clock = useDeliveryClock()
const waiting = computed(() =>
  STAGES.flatMap((stage) =>
    (live?.board.value?.columns[stage] ?? [])
      .filter((card) => card.queue_reason === 'waiting_for_capacity' && card.holder === undefined)
      .map((card) => ({ card, stage, at: Date.parse(card.queue_decided_at ?? '') })),
  ).sort(
    (a, b) => (Number.isFinite(a.at) ? a.at : Infinity) - (Number.isFinite(b.at) ? b.at : Infinity),
  ),
)
function age(at: number) {
  if (!Number.isFinite(at) || at > clock.value) return 'Time unknown'
  return span((clock.value - at) / 1000)
}
const ticketLabel = useTicketLabel()
</script>

<template>
  <section
    v-if="waiting.length"
    aria-label="Waiting for capacity now"
    class="flex flex-col gap-2 rounded-lg border p-4 text-sm"
  >
    <h2 class="font-semibold">Waiting for capacity now ({{ waiting.length }})</h2>
    <p class="text-muted-foreground">
      Up to five oldest holds on this board. Time starts when the current queue decision was
      recorded and is independent of the selected range.
    </p>
    <ul class="divide-y">
      <li
        v-for="{ card, stage, at } in waiting.slice(0, 5)"
        :key="card.id"
        class="flex flex-wrap items-baseline gap-2 py-2"
      >
        <TicketHoverCard
          :repository="card.repository"
          :ticket="card.id"
          class="font-medium underline"
          >{{ ticketLabel(card.repository, card.id) }}</TicketHoverCard
        >
        <span>{{ STAGE_LABELS[stage] }}</span>
        <span class="min-w-0 flex-1 break-words">{{ card.title }}</span>
        <span class="tabular-nums">{{ age(at) }}</span>
      </li>
    </ul>
  </section>
</template>
