<script setup lang="ts">
import { computed } from 'vue'
import { ESTIMATE_NOTE, cost, count } from '../../lib/format'
import { share, type Dashboard } from '../../lib/factory'
import TileFigure from '../TileFigure.vue'
import { Card, CardDescription, CardFooter, CardHeader } from '@/components/ui/card'

// The factory's four figures at a glance: runs, pull requests opened, cost per PR and measurement
// spend. A count of nothing reads 0; a median of nothing has no figure, and the footer says why.
const { dashboard } = defineProps<{ dashboard: Dashboard }>()

const stateRuns = (key: string): number =>
  dashboard.runs.by_state.find((row) => row.key === key)?.runs ?? 0
const quiet = (): boolean => dashboard.prs.opened === 0
const NONE_OPENED = 'no pull requests opened in this range'
const costNote = computed(() => {
  if (quiet()) return NONE_OPENED
  const { priced, of, complete } = dashboard.cost
  if (complete === undefined) return `median; ${String(priced)} of ${String(of)} PRs priced`
  return `Median recorded spend · ${String(of)} PRs opened · ${String(complete)} complete · ${String(priced - complete)} partial · ${String(of - priced)} unknown`
})
const figures = computed(() => {
  const { autonomy, merged_cost: cost, fix_rounds: rounds } = dashboard
  const known = autonomy.autonomous + autonomy.assisted
  const minutes = cost?.median_owner_minutes
  const merged = rounds?.reduce((sum, row) => sum + row.merged, 0) ?? 0
  const clean = rounds?.find((row) => row.rounds === 0)?.merged ?? 0
  return [
    {
      label: 'Agent-only commits',
      value: known ? share(autonomy.autonomous, known) : null,
      note: `${String(autonomy.autonomous)} of ${String(known)} classified merges · ${String(autonomy.unknown)} unknown. Manual approvals may still apply.`,
    },
    {
      label: 'Merged without a fix request',
      value: merged ? share(clean, merged) : null,
      note: `${String(clean)} of ${String(merged)} tracked merges. Includes review returns, CI and conflicts.`,
    },
    {
      label: 'Owner time per merge',
      value: minutes == null ? null : `${String(minutes)} min`,
      note: `Median across ${String(cost?.owner_recorded ?? 0)} of ${String(cost?.merged ?? 0)} merges recorded in the period.`,
    },
  ]
})
</script>

<template>
  <section
    v-if="dashboard.prs.merged || dashboard.merged_cost?.merged"
    aria-label="Delivery effectiveness"
    class="grid grid-cols-1 gap-3 @xl/analytics:grid-cols-3"
  >
    <Card v-for="item in figures" :key="item.label" role="group" :aria-label="item.label" size="sm">
      <CardHeader>
        <CardDescription>{{ item.label }}</CardDescription>
        <TileFigure :value="item.value" />
      </CardHeader>
      <CardFooter class="text-muted-foreground">{{ item.note }}</CardFooter>
    </Card>
  </section>

  <section
    aria-label="At a glance"
    class="grid grid-cols-1 gap-3 @min-[20rem]/analytics:grid-cols-2 @5xl/analytics:grid-cols-4"
  >
    <Card class="@container/card" size="sm" role="group" aria-label="Runs">
      <CardHeader>
        <CardDescription>Runs</CardDescription>
        <TileFigure :value="count(dashboard.runs.total)" />
      </CardHeader>
      <CardFooter class="text-muted-foreground">
        <p>
          {{ stateRuns('finished') }} finished, {{ stateRuns('failed') }} failed,
          {{ stateRuns('stopped') }} stopped
        </p>
      </CardFooter>
    </Card>
    <Card class="@container/card" size="sm" role="group" aria-label="PRs opened">
      <CardHeader>
        <CardDescription>PRs opened</CardDescription>
        <TileFigure :value="count(dashboard.prs.opened)" />
      </CardHeader>
      <CardFooter class="text-muted-foreground">
        <p>{{ dashboard.prs.open }} open, {{ dashboard.prs.closed }} closed unmerged</p>
      </CardFooter>
    </Card>
    <Card class="@container/card" size="sm" role="group" aria-label="Cost per PR">
      <CardHeader>
        <CardDescription>Cost per PR</CardDescription>
        <TileFigure
          :value="
            dashboard.cost.median === null
              ? null
              : cost(dashboard.cost.median, dashboard.cost.estimated)
          "
        />
      </CardHeader>
      <CardFooter class="text-muted-foreground">
        <p :title="dashboard.cost.estimated ? ESTIMATE_NOTE : undefined">
          {{ costNote }}
        </p>
      </CardFooter>
    </Card>
    <Card class="@container/card" size="sm" role="group" aria-label="Measurement spend">
      <CardHeader>
        <CardDescription>Measurement spend</CardDescription>
        <TileFigure
          :value="dashboard.cost.measurement === null ? null : cost(dashboard.cost.measurement)"
        />
      </CardHeader>
      <CardFooter class="text-muted-foreground">
        <p>
          {{
            dashboard.cost.measurement === null
              ? 'No measurement costs recorded'
              : 'Recorded evaluation and judge costs'
          }}
        </p>
      </CardFooter>
    </Card>
  </section>
</template>
