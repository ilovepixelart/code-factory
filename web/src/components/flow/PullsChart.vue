<script setup lang="ts">
import { Analytics01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { computed, ref, shallowRef, watch, type Component } from 'vue'
import type { ChartPoint } from '../../lib/factory'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'

// Shipped includes all recorded merges. The chart is only for PRs opened through the board.
const { points, weekly } = defineProps<{ points: ChartPoint[]; weekly: boolean }>()
const quiet = computed(() => points.every((p) => p.opened === 0 && p.merged === 0))
const plot = shallowRef<Component>()
const unavailable = ref(false)

// Load the renderer only for a populated range. The totals remain usable if a bundle
// disappears during an upgrade or the connection drops after the data arrives.
watch(
  quiet,
  async (empty) => {
    if (empty || plot.value || unavailable.value) return
    try {
      plot.value = (await import('./PullsPlot.vue')).default
    } catch {
      unavailable.value = true
    }
  },
  { immediate: true },
)
</script>

<template>
  <Card class="gap-4" role="region" aria-labelledby="shipped-heading">
    <CardHeader class="flex items-center gap-2 sm:flex-row">
      <div class="grid flex-1 gap-1">
        <CardTitle><h2 id="shipped-heading">Board-opened PRs</h2></CardTitle>
        <CardDescription>
          Pull requests the board opened per {{ weekly ? 'week' : 'day' }}, and those of them merged
        </CardDescription>
      </div>
    </CardHeader>
    <CardContent class="px-2 sm:px-6">
      <Empty v-if="quiet">
        <EmptyHeader>
          <EmptyMedia variant="icon"
            ><HugeiconsIcon :icon="Analytics01Icon" aria-hidden="true"
          /></EmptyMedia>
          <EmptyTitle>The board opened no pull request in this range</EmptyTitle>
          <EmptyDescription
            >Shipped counts every merge git recorded, opened by the board or not.</EmptyDescription
          >
        </EmptyHeader>
      </Empty>
      <component :is="plot" v-else-if="plot" :points="points" />
      <div
        v-else-if="unavailable"
        class="h-56 overflow-y-auto"
        role="region"
        aria-label="Pull request counts"
        tabindex="0"
      >
        <p class="mb-2 text-sm text-muted-foreground" role="status">
          Chart unavailable. Showing pull request counts.
        </p>
        <dl class="divide-y text-sm tabular-nums">
          <div
            v-for="point in points"
            :key="point.start"
            class="flex flex-wrap justify-between gap-2 py-2"
          >
            <dt>{{ point.label }}</dt>
            <dd>{{ point.opened }} opened · {{ point.merged }} merged</dd>
          </div>
        </dl>
      </div>
      <div v-else>
        <span class="sr-only" role="status">Loading pull request chart</span>
        <Skeleton class="h-56 w-full" />
      </div>
    </CardContent>
  </Card>
</template>
