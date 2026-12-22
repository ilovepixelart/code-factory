<script setup lang="ts">
import { VisArea, VisAxis, VisLine, VisXYContainer } from '@unovis/vue'
import { computed } from 'vue'
import type { ChartPoint } from '../../lib/factory'
import {
  ChartContainer,
  ChartCrosshair,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
  componentToString,
  type ChartConfig,
} from '@/components/ui/chart'

const { points } = defineProps<{ points: ChartPoint[] }>()

type Data = ChartPoint

const chartConfig = {
  opened: { label: 'Opened', color: 'var(--chart-1)' },
  merged: { label: 'Merged', color: 'var(--chart-3)' },
} satisfies ChartConfig

const svgDefs = (['opened', 'merged'] as const)
  .map(
    (key) => `
  <linearGradient id="fill-${key}" x1="0" y1="0" x2="0" y2="1">
    <stop offset="5%" stop-color="var(--color-${key})" stop-opacity="0.48" />
    <stop offset="95%" stop-color="var(--color-${key})" stop-opacity="0.02" />
  </linearGradient>`,
  )
  .join('')

const at = (d: Data): number => d.start * 1000
const byTime = computed(() => new Map(points.map((p) => [at(p), p])))
const tick = (x: number | Date): string => byTime.value.get(Number(x))?.tick ?? ''
// A tick under at most seven buckets, the last always among them.
const ticks = computed(() => {
  const step = Math.ceil(points.length / 7)
  return points.filter((_, n) => (points.length - 1 - n) % step === 0).map(at)
})
const label = (x: number | Date): string => byTime.value.get(Number(x))?.label ?? ''
const spoken = computed(() =>
  points
    .map((p) => `${p.label}: opened ${String(p.opened)}, merged ${String(p.merged)}`)
    .join('; '),
)
const tooltip = componentToString(chartConfig, ChartTooltipContent, { labelFormatter: label })
const COLOR = [chartConfig.opened.color, chartConfig.merged.color]
</script>

<template>
  <ChartContainer
    :config="chartConfig"
    class="aspect-auto h-56 w-full"
    :cursor="false"
    role="img"
    :aria-label="spoken"
  >
    <VisXYContainer :data="points" :svg-defs="svgDefs" :margin="{ left: 8, right: 24 }">
      <VisArea :x="at" :y="(d: Data) => d.opened" color="url(#fill-opened)" :opacity="0.6" />
      <VisArea :x="at" :y="(d: Data) => d.merged" color="url(#fill-merged)" :opacity="0.6" />
      <VisLine :x="at" :y="(d: Data) => d.opened" :color="COLOR[0]" :line-width="2" />
      <VisLine :x="at" :y="(d: Data) => d.merged" :color="COLOR[1]" :line-width="2" />
      <VisAxis
        type="x"
        :x="at"
        :tick-line="false"
        :domain-line="false"
        :grid-line="false"
        :tick-values="ticks"
        :tick-format="tick"
      />
      <VisAxis type="y" :num-ticks="3" :tick-line="false" :domain-line="false" />
      <ChartTooltip />
      <ChartCrosshair :template="tooltip" :color="COLOR" />
    </VisXYContainer>
    <ChartLegendContent />
  </ChartContainer>
</template>
