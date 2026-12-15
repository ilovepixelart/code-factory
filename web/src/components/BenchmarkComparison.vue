<script setup lang="ts">
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { FieldLabel } from '@/components/ui/field'
import DataTable from './data-table/DataTable.vue'
import type { DataTableColumn } from './data-table/features'
import { computed, ref, useId } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask } from '../lib/actions'
import type { BenchmarkResult } from '../lib/benchmarks'
import { compareTasks, type TaskAttempt } from '../lib/benchmarkComparison'
import { BENCHMARKS_PATH } from '../lib/queryKeys'
import { refusalText } from '../lib/notice'

type Compared = ReturnType<typeof compareTasks>[number]
const props = defineProps<{ runs: BenchmarkResult[] }>()
const columns: DataTableColumn<Compared>[] = [
  { accessorFn: (row) => row.task.task_id, id: 'task', header: 'Task' },
  { accessorFn: (row) => row.task.run_no, id: 'attempt', header: 'Attempt' },
  { accessorFn: (row) => row.task.role, id: 'role', header: 'Role' },
  { accessorKey: 'change', header: 'Outcome change' },
]
const fieldId = useId()
const baseline = ref(0)
const candidate = ref(0)
const ready = computed(
  () =>
    baseline.value !== candidate.value &&
    [baseline.value, candidate.value].every((id) => props.runs.some((run) => run.id === id)),
)
function selectRun(side: string, value: unknown) {
  const selection = side === 'Baseline' ? baseline : candidate
  selection.value = Number(value)
}
const comparison = useQuery({
  queryKey: computed(() => ['benchmark-task-comparison', baseline.value, candidate.value] as const),
  enabled: ready,
  queryFn: async ({ queryKey: [, first, second], signal }) => {
    const load = (id: number) =>
      ask<{ task_runs: TaskAttempt[] }>(`${BENCHMARKS_PATH}/${String(id)}`, signal)
    const [a, b] = await Promise.all([load(first), load(second)])
    if (!a.task_runs.length || !b.task_runs.length) return []
    return compareTasks(a.task_runs, b.task_runs)
  },
})
</script>

<template>
  <div data-comparison class="grid gap-4 rounded-xl bg-card p-4 text-sm ring-1 ring-foreground/10">
    <h4 class="font-medium">Compare two runs</h4>
    <div class="grid gap-4 md:grid-cols-2">
      <div
        v-for="side in ['Baseline', 'Candidate'] as const"
        :key="side"
        class="grid min-w-0 gap-2"
      >
        <FieldLabel :for="fieldId + side"> {{ side }}</FieldLabel>
        <NativeSelect
          :id="fieldId + side"
          class="w-full min-w-0"
          :model-value="side === 'Baseline' ? baseline : candidate"
          @update:model-value="selectRun(side, $event)"
        >
          <NativeSelectOption :value="0">Select run</NativeSelectOption>
          <NativeSelectOption
            v-for="run in runs"
            :key="run.id"
            :value="run.id"
            :disabled="run.id === (side === 'Baseline' ? candidate : baseline)"
          >
            {{
              [
                run.setup.agent,
                run.setup.model,
                '#' + String(run.id),
                new Date(run.recorded_at).toLocaleString(),
              ]
                .filter(Boolean)
                .join(' · ')
            }}
          </NativeSelectOption>
        </NativeSelect>
      </div>
    </div>
    <div v-if="ready" aria-live="polite">
      <p v-if="comparison.error.value">{{ refusalText(comparison.error.value) }}</p>
      <p v-else-if="comparison.isPending.value">Loading task evidence…</p>
      <p v-else-if="comparison.data.value?.length === 0">
        Task evidence is missing from one or both runs.
      </p>
      <DataTable
        v-else
        :columns="columns"
        :data="comparison.data.value ?? []"
        :row-id="(row: Compared) => row.key"
        caption="Recorded task outcomes by attempt"
        prefix="benchmark_tasks_"
        stacked="labelled"
      />
    </div>
  </div>
</template>
