<script setup lang="ts">
import { Progress } from '@/components/ui/progress'
import type { FixRoundOutcome } from '../../lib/factory'
import SectionCard from '../SectionCard.vue'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'
import { NUMBER } from '../data-table/look'

const { rows } = defineProps<{ rows: FixRoundOutcome[] }>()
const columns: DataTableColumn<FixRoundOutcome>[] = [
  { accessorKey: 'rounds', header: 'Repair requests', meta: NUMBER },
  { accessorKey: 'merged', header: 'Merged', meta: NUMBER },
  { accessorKey: 'closed', header: 'Closed unmerged', meta: NUMBER },
  { accessorKey: 'open', header: 'Open', meta: NUMBER },
  { accessorKey: 'merge_rate', header: 'Merge rate', meta: NUMBER },
]
const percent = new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 })
</script>

<template>
  <SectionCard
    heading="fix-rounds-heading"
    title="Merge outcomes by repair round"
    :count="rows.length"
    show-description
    description="Review returns and recorded CI or conflict rounds for PRs opened in this range. Merge rate uses merged and closed PRs."
  >
    <DataTable
      :columns="columns"
      :data="rows"
      :row-id="(row: FixRoundOutcome) => String(row.rounds)"
      caption="Pull request merge outcomes by repair round"
      prefix="fix_rounds_"
      stacked="labelled"
    >
      <template #cell-merge_rate="{ row }">
        <div class="flex items-center justify-end gap-3 tabular-nums">
          <Progress
            v-if="row.merge_rate !== null"
            aria-hidden="true"
            :model-value="100 * row.merge_rate"
            class="w-24 hidden lg:flex [&>[data-slot=progress-indicator]]:bg-chart-3"
          />
          <span class="min-w-14 text-right">{{
            row.merge_rate === null ? 'No completed PRs' : percent.format(row.merge_rate)
          }}</span>
        </div>
      </template>
    </DataTable>
  </SectionCard>
</template>
