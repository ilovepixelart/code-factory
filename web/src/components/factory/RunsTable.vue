<script setup lang="ts">
import { Progress } from '@/components/ui/progress'
import { ref } from 'vue'
import { share, type Runs } from '../../lib/factory'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'
import { AMOUNT } from '../data-table/look'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'

// The runs of the range counted by one of five keys, each with its share of all runs; the key is
// chosen in a tab strip, and the rows sort in the address under `runs_`.
const { runs } = defineProps<{ runs: Runs }>()

type Grouping = 'by_stage' | 'by_state' | 'by_source' | 'by_model' | 'by_agent'
type Row = Runs[Grouping][number]
const GROUPINGS: { value: Grouping; label: string }[] = [
  { value: 'by_stage', label: 'Stage' },
  { value: 'by_state', label: 'State' },
  { value: 'by_source', label: 'Source' },
  { value: 'by_model', label: 'Model' },
  { value: 'by_agent', label: 'Agent' },
]
const grouping = ref<Grouping>('by_stage')
const COLUMNS: DataTableColumn<Row>[] = [
  {
    id: 'key',
    accessorFn: (row) => row.key || 'unknown',
    header: 'Key',
    meta: { cell: 'font-mono whitespace-normal wrap-anywhere' },
  },
  { accessorKey: 'runs', header: 'Runs', meta: AMOUNT },
  { id: 'share', accessorFn: (row) => row.runs, header: 'Share', meta: AMOUNT },
]
</script>

<template>
  <div class="grid min-w-0 grid-cols-1 gap-3">
    <Tabs :model-value="grouping" @update:model-value="grouping = $event as Grouping">
      <TabsList
        aria-label="Group runs by"
        class="max-[24rem]:w-full max-[24rem]:flex-wrap max-[24rem]:h-auto!"
      >
        <TabsTrigger
          v-for="g in GROUPINGS"
          :key="g.value"
          :value="g.value"
          class="max-[24rem]:basis-[28%] max-[24rem]:h-8"
          >{{ g.label }}</TabsTrigger
        >
      </TabsList>
    </Tabs>
    <DataTable
      :columns="COLUMNS"
      :data="runs[grouping]"
      :row-id="(row: Row) => row.key"
      caption="Runs"
      prefix="runs_"
    >
      <template #cell-share="{ row }">
        <div class="flex items-center justify-end gap-3">
          <Progress
            v-if="runs.total"
            aria-hidden="true"
            :model-value="(100 * row.runs) / runs.total"
            class="hidden sm:flex w-28 [&>[data-slot=progress-indicator]]:bg-chart-1"
          />
          <span class="w-10 text-right">{{ share(row.runs, runs.total) }}</span>
        </div></template
      >
    </DataTable>
  </div>
</template>
