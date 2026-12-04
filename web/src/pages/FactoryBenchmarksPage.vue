<script setup lang="ts">
import BenchmarkComparison from '../components/BenchmarkComparison.vue'
import AnalyticsFrame from '../components/AnalyticsFrame.vue'
import SectionCard from '../components/SectionCard.vue'
import DataTable from '../components/data-table/DataTable.vue'
import type { DataTableColumn } from '../components/data-table/features'
import { Button } from '@/components/ui/button'
import { useBenchmarks, type BenchmarkResult } from '../lib/benchmarks'
import { refusalText } from '../lib/notice'

const { query, groups } = useBenchmarks()
const percent = (value: number | null) =>
  value === null
    ? 'Unknown'
    : new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 2 }).format(value)

const columns: DataTableColumn<BenchmarkResult>[] = [
  { accessorKey: 'recorded_at', header: 'Completed' },
  { accessorKey: 'setup', header: 'Setup' },
  { accessorFn: (row) => row.benchmark.runner, id: 'runner', header: 'Runner' },
  { accessorKey: 'runs', header: 'Runs' },
  { id: 'scores', header: 'Scores' },
  { id: 'cases', header: 'Test cases' },
  { accessorKey: 'cost', header: 'Cost (USD)' },
]
function caseLabel({ benchmark }: BenchmarkResult) {
  const cases = benchmark.cases
  if (!cases) return 'Not reported'
  const { passed, failed, skipped, cancelled } = cases
  const total = passed + failed + skipped + cancelled
  if (!total) return '0 cases'
  return [
    `${String(passed)}/${String(total)} passed`,
    failed && `${String(failed)} failed`,
    skipped && `${String(skipped)} skipped`,
    cancelled && `${String(cancelled)} cancelled`,
  ]
    .filter(Boolean)
    .join(' · ')
}
function setupLabel(row: BenchmarkResult) {
  const setup = row.setup
  return [
    setup.model,
    setup.runtime,
    setup.agent,
    setup.connection,
    setup.instructions,
    setup.lesson,
    setup.memory ? 'Memory enabled' : '',
  ]
    .filter(Boolean)
    .join(' · ')
}
</script>

<template>
  <AnalyticsFrame
    page="/analytics/benchmarks"
    what="the benchmarks"
    ranged
    :ready="!!query.data.value"
    :busy="query.isFetching.value"
    :failed="query.error.value ? refusalText(query.error.value) : ''"
    @retry="void query.refetch()"
  >
    <SectionCard heading="benchmarks-heading" title="Results" :empty="groups.length === 0">
      <template #empty>No completed benchmarks in this range.</template>
      <section v-for="group in groups" :key="group.key" class="grid gap-2 p-3">
        <h3 class="font-semibold">{{ group.first.repository }} / {{ group.first.set_name }}</h3>
        <p class="text-muted-foreground break-all text-sm">
          {{ group.first.setup.stage }} · {{ group.first.kind }} ·
          {{ group.first.benchmark.revision }}
        </p>
        <DataTable
          :columns="columns"
          :data="group.items"
          :row-id="(row: BenchmarkResult) => String(row.id)"
          :caption="group.first.repository + ' / ' + group.first.set_name"
          prefix="benchmarks_"
          stacked="labelled"
        >
          <template #cell-recorded_at="{ row }"
            ><time :datetime="row.recorded_at">{{
              new Date(row.recorded_at).toLocaleString()
            }}</time></template
          >
          <template #cell-setup="{ row }">{{ setupLabel(row) }}</template>
          <template #cell-scores="{ row }">
            <template v-if="row.kind === 'build'"
              >Pass@1 {{ percent(row.pass_at_1) }} · Pass@{{ row.benchmark.k }}
              {{ percent(row.pass_at_k) }}</template
            >
            <template v-else
              >Caught {{ percent(row.caught) }} · False findings {{ row.false_findings }} · Failed
              {{ row.failed }}</template
            >
          </template>
          <template #cell-cases="{ row }">{{ caseLabel(row) }}</template>
          <template #cell-cost="{ row }">{{ row.cost ?? 'Unknown' }}</template>
        </DataTable>
        <BenchmarkComparison v-if="group.items.length > 1" :runs="group.items" />
      </section>
      <Button
        v-if="query.hasNextPage.value"
        type="button"
        :disabled="query.isFetching.value"
        variant="secondary"
        @click="void query.fetchNextPage()"
        >Load more results</Button
      >
    </SectionCard>
  </AnalyticsFrame>
</template>
