<script setup lang="ts">
import { computed } from 'vue'
import type { Dashboard } from '../../lib/factory'
import { share } from '../../lib/factory'
import { span } from '../../lib/format'
import ContentCard from '../ContentCard.vue'
import { CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'

const { prs, cycle } = defineProps<Pick<Dashboard, 'prs' | 'cycle'>>()
const outcomes = computed(() => [
  { label: 'Merged', count: prs.merged, color: 'bg-chart-3' },
  { label: 'Still open', count: prs.open, color: 'bg-chart-1' },
  { label: 'Closed unmerged', count: prs.closed, color: 'bg-chart-4' },
])
const stages = {
  kickoff_to_pr: 'First run to PR',
  pr_to_review: 'PR to first review',
  review_to_merge: 'Review to merge',
}
// A common scale compares durations. Each median uses its own measured PRs.
const longest = computed(() => Math.max(1, ...cycle.stages.map((s) => s.median ?? 0)))
const completed = computed(() => prs.merged + prs.closed)
const percent = new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 })
</script>

<template>
  <div v-if="prs.opened" class="grid gap-4 lg:grid-cols-2">
    <ContentCard padded role="region" aria-labelledby="pr-outcomes-heading">
      <CardHeader>
        <CardTitle><h2 id="pr-outcomes-heading">Pull request outcomes</h2></CardTitle>
        <CardDescription>PRs opened in this range</CardDescription>
      </CardHeader>
      <CardContent class="grid gap-4">
        <div aria-hidden="true" class="flex h-3 overflow-hidden rounded-full">
          <span
            v-for="item in outcomes"
            :key="item.label"
            :class="item.color"
            :style="{ width: `${String((item.count / prs.opened) * 100)}%` }"
          />
        </div>
        <dl class="grid gap-3">
          <div v-for="item in outcomes" :key="item.label" class="flex items-center justify-between">
            <dt class="flex items-center gap-2">
              <span class="size-2 rounded-full" :class="item.color" />{{ item.label }}
            </dt>
            <dd class="tabular-nums font-medium">
              {{ item.count
              }}<span class="inline-block w-16 text-right text-muted-foreground font-normal">{{
                share(item.count, prs.opened)
              }}</span>
            </dd>
          </div>
        </dl>
        <p v-if="completed" class="border-t pt-3 text-sm text-muted-foreground">
          {{ percent.format(prs.closed / completed) }} of completed PRs closed unmerged
        </p>
      </CardContent>
    </ContentCard>
    <ContentCard padded role="region" aria-labelledby="cycle-heading">
      <CardHeader>
        <CardTitle><h2 id="cycle-heading">Time to merge</h2></CardTitle>
        <CardDescription>Median durations for merged PRs opened in this range</CardDescription>
      </CardHeader>
      <CardContent class="grid gap-4">
        <div v-for="row in cycle.stages" :key="row.stage" class="grid gap-1.5">
          <div class="flex flex-wrap justify-between gap-x-2">
            <span>{{ stages[row.stage] }}</span>
            <span v-if="row.median === null" class="text-muted-foreground">No data</span>
            <span v-else class="font-medium tabular-nums"
              ><span class="mr-3 text-sm text-muted-foreground"
                >{{ row.count }} {{ row.count === 1 ? 'PR' : 'PRs' }}</span
              >{{ span(row.median) }}</span
            >
          </div>
          <Progress
            v-if="row.median !== null"
            aria-hidden="true"
            :model-value="(100 * row.median) / longest"
            class="[&>[data-slot=progress-indicator]]:bg-chart-1"
          />
        </div>
        <p class="border-t pt-3 flex flex-wrap justify-between gap-2">
          <span>First run to merge</span>
          <span v-if="cycle.total.median === null" class="text-muted-foreground">No data</span>
          <span v-else class="font-semibold tabular-nums"
            ><span class="mr-3 text-sm font-normal text-muted-foreground"
              >{{ cycle.total.count }} {{ cycle.total.count === 1 ? 'PR' : 'PRs' }}</span
            >{{ span(cycle.total.median) }}</span
          >
        </p>
      </CardContent>
    </ContentCard>
  </div>
</template>
