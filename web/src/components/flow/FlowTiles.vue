<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { count, span } from '../../lib/format'
import type { Flow } from '../../lib/metrics'
import { branchList, heldList, perDay } from '../../lib/shipped'
import FigureHeading from './FigureHeading.vue'
import { Card, CardFooter } from '@/components/ui/card'
import { cn } from '@/lib/utils'

// Flow's throughput, after its outcomes (OutcomeTiles) and what held (HeldTiles), as dashboard-01's
// section cards: what shipped, how long it took, the median time per column and what is in flight. Each card
// is a group named for its figure; a figure with nothing to show is `null`, drawn as a placeholder.
const { flow } = defineProps<{ flow: Flow }>()
const route = useRoute()
const canBrowse = computed(
  () =>
    flow.other_in_flight !== undefined &&
    (flow.other_in_flight.length > 0 ||
      (flow.stuck.length > 0 && flow.stuck.length === flow.in_flight)),
)
const flightNote = computed(() => {
  const limit = span(flow.stuck_after)
  if (flow.stuck.length) return `${String(flow.stuck.length)} stuck · on a branch over ${limit}`
  if (flow.unknown_branch_ages) return `${String(flow.unknown_branch_ages)} with unknown branch age`
  return `none on a branch over ${limit}`
})

const COLUMNS = [
  ['spec', 'Spec'],
  ['build', 'Build'],
  ['review', 'Review'],
] as const

const withTicket = computed(() => flow.merged.filter((m) => m.ticket !== null).length)
const daily = computed(() => perDay(flow.merged.length, flow.since, flow.now))
const tiles = computed(() => [
  {
    name: 'Shipped',
    value: count(flow.merged.length),
    note: `All recorded merges · ${String(daily.value)} a day · ${String(withTicket.value)} with a ticket`,
    to: flow.merged.length ? heldList(route.query, null) : null,
  },
  {
    name: 'Lead time',
    value: flow.lead.median === null ? null : span(flow.lead.median),
    note: leadNote(),
    to: null,
  },
  ...COLUMNS.map(([key, label]) => ({
    name: `${label} time`,
    value: minutes(flow.columns[key]),
    note: 'median per merged ticket',
    to: null,
  })),
])

// Column times are whole minutes from the board's clock: under one is not zero time.
function minutes(value: number | null): string | null {
  if (value === null) return null
  return value < 1 ? 'under 1m' : span(value * 60)
}

function leadNote(): string {
  const { p85, count: measured } = flow.lead
  const p95 = flow.lead.p95 ?? null
  if (p95 !== null) {
    const sample = `Median filing to merge · ${String(measured)} of ${String(flow.merged.length)} measured`
    return measured > 1 ? `${sample} · p95 ${span(p95)}` : sample
  }
  // The figures time from a ticket's filing only; a merge without one is timed from its first commit.
  const fromCommit = flow.merged.filter((m) => m.from === 'first_commit').length
  if (p85 === null && fromCommit)
    return `no filed ticket to time from; ${String(fromCommit)} timed from a first commit`
  if (p85 === null) return 'no measured lead times'
  return `median from filing to merge; 85% within ${span(p85)}`
}
</script>

<template>
  <section
    aria-label="At a glance"
    class="grid grid-cols-1 gap-3 @min-[20rem]/analytics:grid-cols-2 @xl/analytics:grid-cols-3"
  >
    <Card
      v-for="t in tiles"
      :key="t.name"
      class="@container/card relative"
      size="sm"
      role="group"
      :aria-label="t.name"
    >
      <FigureHeading :name="t.name" :value="t.value" :to="t.to" />
      <CardFooter class="text-muted-foreground">
        <p>{{ t.note }}</p>
      </CardFooter>
    </Card>
    <Card class="@container/card relative" size="sm" role="group" aria-label="In flight">
      <FigureHeading
        name="In flight now"
        :value="String(flow.in_flight)"
        :to="canBrowse ? branchList(route.query, true) : null"
        heading="stuck-heading"
      />
      <CardFooter :class="cn(flow.stuck.length ? 'text-destructive' : 'text-muted-foreground')">
        <a
          v-if="!canBrowse && flow.stuck.length"
          href="#stuck-heading"
          class="underline underline-offset-4 after:absolute after:inset-0"
          >{{ flightNote }}</a
        >
        <p v-else>{{ flightNote }}</p>
      </CardFooter>
    </Card>
  </section>
</template>
