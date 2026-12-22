<script setup lang="ts">
import { computed, inject } from 'vue'
import { useTicketLabel } from '@/lib/ticketLabel'
import { BOARD } from '@/lib/live'
import { STAGES, STAGE_LABELS } from '@/lib/board'
import { ticketHref } from '@/lib/ticket'

const ticketLabel = useTicketLabel()
const board = inject(BOARD, null)
const groups = computed(() => {
  const cards = STAGES.flatMap((stage) => board?.board.value?.columns[stage] ?? [])
  const entries = new Map<string, typeof cards>()
  for (const card of cards) {
    const label = card.labels.find((item) => /^group-[a-f0-9]{12}$/.test(item))
    if (!label) continue
    const rows = entries.get(label) ?? []
    rows.push(card)
    entries.set(label, rows)
  }
  return [...entries].filter(([, items]) => items.some((item) => item.stage !== 'merged'))
})
</script>
<template>
  <section v-if="groups.length" class="grid gap-3" aria-label="Active work packages">
    <h2 class="font-semibold">Active work packages</h2>
    <article
      v-for="[label, items] in groups"
      :key="label"
      class="grid gap-2 rounded-lg border p-4 text-sm"
    >
      <h3 class="font-medium">
        {{ items[0]?.title }} · {{ items.filter((item) => item.stage === 'merged').length }} of
        {{ items.length }} merged
      </h3>
      <a
        v-for="item in items"
        :key="ticketHref(item.repository, item.id)"
        :href="ticketHref(item.repository, item.id)"
        class="flex flex-wrap justify-between gap-2 border-t py-2 hover:underline"
      >
        <span>{{ item.repository }} · {{ ticketLabel(item.repository, item.id) }}</span>
        <span
          >{{ STAGE_LABELS[item.stage] }} ·
          {{
            item.runs.length
              ? 'Running'
              : item.blocked || item.halted || item.queue || item.hold?.detail || 'No active run'
          }}</span
        >
      </a>
    </article>
  </section>
</template>
