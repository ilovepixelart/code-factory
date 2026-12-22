<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Analytics01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { flowReport } from '../../lib/flowReports'
import { refusalText } from '../../lib/notice'
import SectionCard from '../SectionCard.vue'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'
import { NUMBER } from '../data-table/look'

import { Progress } from '@/components/ui/progress'

interface GateTiming {
  step: string
  runs: number
  median: number | null
  slowest: number | null
  budget: number | null
}

const columns: DataTableColumn<GateTiming>[] = [
  { accessorKey: 'step', header: 'Step' },
  { accessorKey: 'runs', header: 'Runs', meta: NUMBER },
  { accessorKey: 'median', header: 'Median', meta: NUMBER },
  { accessorKey: 'slowest', header: 'Slowest', meta: NUMBER },
  { accessorKey: 'budget', header: 'Budget', meta: NUMBER },
]
const { data, error, isPending } = useQuery(
  computed(() => flowReport<GateTiming[]>('gate-timings')),
)
const scale = computed(() => Math.max(1, ...(data.value ?? []).map((row) => row.median ?? 0)))
const seconds = (value: number | null): string => (value === null ? '-' : `${String(value)} s`)
</script>

<template>
  <SectionCard
    heading="gate-timings-heading"
    title="Gate timings"
    :count="data?.length ?? null"
    :empty="data?.length === 0 && !error"
  >
    <template #empty>
      <Empty>
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <HugeiconsIcon :icon="Analytics01Icon" aria-hidden="true" />
          </EmptyMedia>
          <EmptyTitle>No recorded gate timings</EmptyTitle>
          <EmptyDescription>Gate runs that report phase timings appear here.</EmptyDescription>
        </EmptyHeader>
      </Empty>
    </template>
    <div class="flex min-w-0 flex-col gap-3 text-sm">
      <p v-if="error" role="alert" class="mt-3 text-sm">{{ refusalText(error) }}</p>
      <p v-else-if="isPending" class="mt-3 text-sm">Reading gate timings…</p>
      <div v-else-if="data?.length" class="overflow-x-auto">
        <p class="text-muted-foreground mb-2 text-sm">
          Latest 25 check runs with phase results across repositories
        </p>
        <DataTable
          stacked="labelled"
          :columns="columns"
          :data="data"
          :row-id="(row: GateTiming) => row.step"
          caption="Gate timings"
          prefix="gate_"
        >
          <template #cell-median="{ row }">
            <div class="flex items-center gap-3 md:justify-end">
              <Progress
                v-if="row.median !== null"
                :model-value="(100 * row.median) / scale"
                aria-hidden="true"
                class="hidden md:flex w-28"
                :class="
                  row.budget !== null && row.median > row.budget
                    ? '[&>[data-slot=progress-indicator]]:bg-destructive'
                    : '[&>[data-slot=progress-indicator]]:bg-chart-1'
                "
              />
              <span class="tabular-nums">{{ seconds(row.median) }}</span>
            </div>
            <span
              v-if="row.median !== null && row.budget !== null && row.median > row.budget"
              class="text-destructive"
              >Over budget</span
            >
          </template>
          <template #cell-slowest="{ row }">{{ seconds(row.slowest) }}</template>
          <template #cell-budget="{ row }">{{ seconds(row.budget) }}</template>
        </DataTable>
      </div>
    </div>
  </SectionCard>
</template>
