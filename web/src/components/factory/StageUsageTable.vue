<script setup lang="ts">
import { cost, count } from '../../lib/format'
import type { StageUsage } from '../../lib/factory'
import SectionCard from '../SectionCard.vue'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'
import { NUMBER } from '../data-table/look'
const { rows } = defineProps<{ rows: StageUsage[] }>()
const columns: DataTableColumn<StageUsage>[] = [
  { accessorKey: 'stage', header: 'Stage' },
  { accessorKey: 'finished', header: 'Finished', meta: NUMBER },
  { accessorKey: 'tokens', header: 'Tokens', meta: NUMBER },
  { accessorKey: 'measured', header: 'Measured', meta: NUMBER },
  { accessorKey: 'usd', header: 'Spend', meta: NUMBER },
  { accessorKey: 'priced', header: 'Priced', meta: NUMBER },
]
</script>
<template>
  <SectionCard
    heading="stage-usage"
    title="Efficiency by stage"
    :count="rows.length"
    show-description
    description="Board runs started in this period. Measured counts runs with token data. Spend includes only priced runs. Finished counts successful exits among ended runs."
  >
    <DataTable
      :columns="columns"
      :data="rows"
      :row-id="(row: StageUsage) => row.stage"
      caption="Token and cost coverage by stage"
      prefix="usage_"
      stacked="labelled"
    >
      <template #cell-finished="{ row }">{{ row.finished }} / {{ row.ended }}</template>
      <template #cell-tokens="{ row }">{{
        row.tokens === null ? 'Unknown' : count(row.tokens)
      }}</template>
      <template #cell-measured="{ row }">{{ row.measured }} / {{ row.runs }}</template>
      <template #cell-usd="{ row }">{{
        row.usd === null ? 'Unknown' : cost(row.usd, row.estimated)
      }}</template>
      <template #cell-priced="{ row }">{{ row.priced }} / {{ row.runs }}</template>
    </DataTable>
  </SectionCard>
</template>
