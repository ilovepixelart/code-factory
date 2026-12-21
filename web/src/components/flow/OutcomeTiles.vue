<script setup lang="ts">
import { computed } from 'vue'
import type { Flow } from '../../lib/metrics'
import { share } from '../../lib/shipped'
import { Progress } from '@/components/ui/progress'
import TileFigure from '../TileFigure.vue'
import { Card, CardDescription, CardFooter, CardHeader } from '@/components/ui/card'

// What the range's work came to, first on the page (docs/ui.md, Flow): the share of merges that
// held first time, the share that needed a person's hand, and the share of started builds that
// merged. Older responses can omit the completion metric.
const { flow } = defineProps<{ flow: Flow }>()

const percent = (part: number, whole: number): number | null => (whole ? share(part, whole) : null)

const tiles = computed(() => {
  const merged = flow.merged.length
  const held = flow.merged.filter((m) => !m.reverted && m.fixes.length === 0).length
  const { assisted, autonomous, unknown } = flow.autonomy
  const classed = assisted + autonomous
  const completion = flow.completion ?? null
  return [
    {
      name: 'Merges that held',
      sample: merged ? String(held) + ' / ' + String(merged) : null,
      tone: '[&>[data-slot=progress-indicator]]:bg-chart-3',
      value: percent(held, merged),
      note: merged
        ? `${String(percent(held, merged))}% · no recorded revert or later fix`
        : 'no merge in this range',
    },
    {
      name: 'Human intervention',
      tone: '[&>[data-slot=progress-indicator]]:bg-chart-4',
      value: percent(assisted, classed),
      note: `${String(assisted)} of ${String(classed)} merges needed a hand commit, ${String(unknown)} unknown`,
    },
    ...(completion
      ? [
          {
            name: 'Builds merged',
            tone: '[&>[data-slot=progress-indicator]]:bg-chart-1',
            value: percent(completion.merged, completion.started),
            note: `${String(completion.merged)} of ${String(completion.started)} tickets with a Build run in this range`,
          },
        ]
      : []),
  ]
})
</script>

<template>
  <section
    aria-label="Outcomes"
    class="grid grid-cols-1 gap-4"
    :class="tiles.length === 3 ? 'md:grid-cols-3' : 'md:grid-cols-2'"
  >
    <Card
      v-for="t in tiles"
      :key="t.name"
      class="@container/card"
      size="sm"
      role="group"
      :aria-label="t.name"
    >
      <CardHeader>
        <CardDescription class="font-medium text-foreground">{{ t.name }}</CardDescription>
        <TileFigure :value="t.sample ?? (t.value === null ? null : `${String(t.value)}%`)" />
      </CardHeader>
      <CardFooter class="flex-col items-start gap-3 text-muted-foreground">
        <Progress
          v-if="t.value !== null"
          :model-value="t.value"
          aria-hidden="true"
          :class="t.tone"
        />
        <p>{{ t.note }}</p>
      </CardFooter>
    </Card>
  </section>
</template>
